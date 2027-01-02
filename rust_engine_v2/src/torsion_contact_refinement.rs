//! Rust kernels for the torsion-contact refinement hot paths.
//!
//! Python reference remains authoritative.  The distance norm, cross product
//! and quartic-overlap arithmetic mirror the frozen torch float64 operations
//! so that native and Python paths agree within the documented tolerance.

use numpy::{PyArray1, PyArray2, PyArray3, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use rayon::prelude::*;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

pub const TORSION_CONTACT_RUST_KERNEL_ID: &str =
    "betelgeuze.engine_v2_native.torsion_contact_refinement.rust/1.0.0";

fn coords2(array: PyReadonlyArray2<'_, f64>, name: &str) -> PyResult<Vec<[f64; 3]>> {
    let view = array.as_array();
    if view.ndim() != 2 || view.shape()[1] != 3 {
        return Err(PyValueError::new_err(format!("{name} must have shape [N,3]")));
    }
    let mut out = Vec::with_capacity(view.shape()[0]);
    for row in view.outer_iter() {
        out.push([row[0], row[1], row[2]]);
    }
    Ok(out)
}

fn vec_f64(array: &PyReadonlyArray1<'_, f64>) -> Vec<f64> {
    array.as_array().iter().copied().collect()
}

fn vec_i64(array: &PyReadonlyArray1<'_, i64>) -> Vec<i64> {
    array.as_array().iter().copied().collect()
}

#[inline]
fn torch_norm3(dx: f64, dy: f64, dz: f64) -> f64 {
    // Matches torch.linalg.vector_norm(dim=-1) on the frozen Linux x86_64
    // float64 kernel: sqrt(fma(z, z, fma(y, y, x*x))).
    dz.mul_add(dz, dy.mul_add(dy, dx * dx)).sqrt()
}

#[inline]
fn dist_torch(a: [f64; 3], b: [f64; 3]) -> f64 {
    torch_norm3(a[0] - b[0], a[1] - b[1], a[2] - b[2])
}

fn quartic(overlap: f64) -> f64 {
    overlap * overlap * overlap * overlap
}

#[pyfunction]
fn p0_torsion_rotated_subtree<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    parent: i64,
    rotor: i64,
    indices: PyReadonlyArray1<'py, i64>,
    delta_radians: f64,
) -> PyResult<&'py PyArray2<f64>> {
    let coords = coords2(coordinates, "coordinates")?;
    if parent < 0 || rotor < 0 {
        return Err(PyValueError::new_err("central bond index is negative"));
    }
    let parent_i = parent as usize;
    let rotor_i = rotor as usize;
    if parent_i >= coords.len() || rotor_i >= coords.len() {
        return Err(PyValueError::new_err("central bond index out of range"));
    }
    let origin = coords[parent_i];
    let axis_vec = [
        coords[rotor_i][0] - origin[0],
        coords[rotor_i][1] - origin[1],
        coords[rotor_i][2] - origin[2],
    ];
    let norm = dist_torch(coords[rotor_i], origin);
    if !norm.is_finite() || norm <= 0.0 {
        return Err(PyValueError::new_err("torsion-contact central bond is degenerate"));
    }
    let axis = [axis_vec[0] / norm, axis_vec[1] / norm, axis_vec[2] / norm];
    let cosine = delta_radians.cos();
    let sine = delta_radians.sin();
    let mut result = coords.clone();
    for raw_index in vec_i64(&indices) {
        if raw_index < 0 || raw_index as usize >= coords.len() {
            return Err(PyValueError::new_err("subtree index out of range"));
        }
        let index = raw_index as usize;
        let vector = [
            coords[index][0] - origin[0],
            coords[index][1] - origin[1],
            coords[index][2] - origin[2],
        ];
        // torch.cross(axis, vector) uses fma(a_i, b_j, -(a_j * b_i)) per axis.
        let cross = [
            axis[1].mul_add(vector[2], -(axis[2] * vector[1])),
            axis[2].mul_add(vector[0], -(axis[0] * vector[2])),
            axis[0].mul_add(vector[1], -(axis[1] * vector[0])),
        ];
        let dot = vector[0] * axis[0] + vector[1] * axis[1] + vector[2] * axis[2];
        let one_minus = 1.0 - cosine;
        let rotated = [
            vector[0] * cosine + cross[0] * sine + dot * axis[0] * one_minus,
            vector[1] * cosine + cross[1] * sine + dot * axis[1] * one_minus,
            vector[2] * cosine + cross[2] * sine + dot * axis[2] * one_minus,
        ];
        result[index] = [
            origin[0] + rotated[0],
            origin[1] + rotated[1],
            origin[2] + rotated[2],
        ];
    }
    let mut flat = Vec::with_capacity(result.len() * 3);
    for row in &result {
        flat.extend_from_slice(row);
    }
    let array = PyArray1::from_vec(py, flat).reshape([result.len(), 3])?;
    Ok(array)
}

#[pyfunction]
fn p0_torsion_receptor_penalty_by_atom<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    epsilon_angstrom: f64,
    receptor_overlap_scale: f64,
) -> PyResult<&'py PyArray1<f64>> {
    let coords = coords2(coordinates, "coordinates")?;
    let lig_radii = vec_f64(&ligand_radii);
    let rec_coords = coords2(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = vec_f64(&receptor_radii);
    if lig_radii.len() != coords.len() || rec_radii.len() != rec_coords.len() {
        return Err(PyValueError::new_err("receptor penalty length mismatch"));
    }
    let mut per_atom = Vec::with_capacity(coords.len());
    for i in 0..coords.len() {
        let mut total = 0.0f64;
        for j in 0..rec_coords.len() {
            let raw = dist_torch(coords[i], rec_coords[j]);
            let distance = if raw > epsilon_angstrom { raw } else { epsilon_angstrom };
            let cutoff = receptor_overlap_scale * (lig_radii[i] + rec_radii[j]);
            let overlap = if cutoff - distance > 0.0 { cutoff - distance } else { 0.0 };
            total += quartic(overlap);
        }
        per_atom.push(total);
    }
    Ok(PyArray1::from_vec(py, per_atom))
}

#[pyfunction]
fn p0_torsion_internal_pair_penalties<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    internal_first: PyReadonlyArray1<'py, i64>,
    internal_second: PyReadonlyArray1<'py, i64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    epsilon_angstrom: f64,
    internal_overlap_scale: f64,
) -> PyResult<&'py PyArray1<f64>> {
    let coords = coords2(coordinates, "coordinates")?;
    let first = vec_i64(&internal_first);
    let second = vec_i64(&internal_second);
    let radii = vec_f64(&ligand_radii);
    if first.len() != second.len() || radii.len() != coords.len() {
        return Err(PyValueError::new_err("internal penalty length mismatch"));
    }
    let mut out = Vec::with_capacity(first.len());
    for k in 0..first.len() {
        let i = first[k];
        let j = second[k];
        if i < 0 || j < 0 || i as usize >= coords.len() || j as usize >= coords.len() {
            return Err(PyValueError::new_err("internal pair index out of range"));
        }
        let raw = dist_torch(coords[i as usize], coords[j as usize]);
        let distance = if raw > epsilon_angstrom { raw } else { epsilon_angstrom };
        let cutoff =
            internal_overlap_scale * (radii[i as usize] + radii[j as usize]);
        let overlap = if cutoff - distance > 0.0 { cutoff - distance } else { 0.0 };
        out.push(quartic(overlap));
    }
    Ok(PyArray1::from_vec(py, out))
}

#[pyfunction]
fn p0_torsion_receptor_clearance<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    receptor_atom_indices: Vec<i64>,
) -> PyResult<&'py PyDict> {
    let coords = coords2(coordinates, "coordinates")?;
    let lig_radii = vec_f64(&ligand_radii);
    let rec_coords = coords2(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = vec_f64(&receptor_radii);
    let rec_indices = receptor_atom_indices;
    if coords.is_empty()
        || rec_coords.is_empty()
        || lig_radii.len() != coords.len()
        || rec_radii.len() != rec_coords.len()
        || rec_indices.len() != rec_coords.len()
    {
        return Err(PyValueError::new_err("receptor clearance shape mismatch"));
    }
    let mut min_distance = f64::INFINITY;
    let mut min_distance_lig = 0usize;
    let mut min_distance_rec = 0usize;
    let mut min_gap = f64::INFINITY;
    let mut min_gap_lig = 0usize;
    let mut min_gap_rec = 0usize;
    let mut min_ratio = f64::INFINITY;
    let mut min_ratio_lig = 0usize;
    let mut min_ratio_rec = 0usize;
    for i in 0..coords.len() {
        for j in 0..rec_coords.len() {
            let distance = dist_torch(coords[i], rec_coords[j]);
            let radii_sum = lig_radii[i] + rec_radii[j];
            let gap = distance - radii_sum;
            let ratio = distance / radii_sum;
            if distance < min_distance {
                min_distance = distance;
                min_distance_lig = i;
                min_distance_rec = j;
            }
            if gap < min_gap {
                min_gap = gap;
                min_gap_lig = i;
                min_gap_rec = j;
            }
            if ratio < min_ratio {
                min_ratio = ratio;
                min_ratio_lig = i;
                min_ratio_rec = j;
            }
        }
    }
    let d = PyDict::new(py);
    d.set_item("minimum_distance_angstrom", min_distance)?;
    d.set_item("minimum_distance_ligand_atom_index", min_distance_lig)?;
    d.set_item(
        "minimum_distance_receptor_atom_index",
        rec_indices[min_distance_rec],
    )?;
    d.set_item("minimum_vdw_surface_gap_angstrom", min_gap)?;
    d.set_item("minimum_vdw_surface_gap_ligand_atom_index", min_gap_lig)?;
    d.set_item(
        "minimum_vdw_surface_gap_receptor_atom_index",
        rec_indices[min_gap_rec],
    )?;
    d.set_item("minimum_vdw_ratio", min_ratio)?;
    d.set_item("minimum_vdw_ratio_ligand_atom_index", min_ratio_lig)?;
    d.set_item(
        "minimum_vdw_ratio_receptor_atom_index",
        rec_indices[min_ratio_rec],
    )?;
    Ok(d)
}


// ---------------------------------------------------------------------------
// Full V6/V7 external refinement loops (batch over poses).
// ---------------------------------------------------------------------------

const RECEPTOR_CHUNK: usize = 4096;
const NEAR_CLEAR_PENALTY: f64 = 1.0 / 4096.0;

#[derive(Clone, Copy)]
struct V2Config {
    overlap_scale: f64,
    maximum_step: f64,
    minimum_step: f64,
    maximum_total_translation: f64,
    maximum_backtracking: usize,
    penalty_tolerance: f64,
    epsilon: f64,
}

#[derive(Clone, Copy)]
struct V3Config {
    overlap_scale: f64,
    maximum_step: f64,
    minimum_step: f64,
    maximum_total_translation: f64,
    maximum_rotation_step: f64,
    minimum_rotation_step: f64,
    maximum_total_rotation: f64,
    maximum_rotation_steps: usize,
    minimum_rotation_relative_reduction: f64,
    maximum_centroid_offset: f64,
    maximum_backtracking: usize,
    penalty_tolerance: f64,
    epsilon: f64,
}

#[derive(Clone, Copy)]
struct V7Config {
    receptor_overlap_scale: f64,
    internal_overlap_scale: f64,
    internal_overlap_weight: f64,
    maximum_baseline_v6_steps: usize,
    maximum_torsions_evaluated: usize,
    maximum_torsion_steps: usize,
    maximum_backtracking: usize,
    maximum_torsion_step: f64,
    minimum_torsion_step: f64,
    maximum_total_torsion_path: f64,
    maximum_centroid_offset: f64,
    minimum_selected_receptor: f64,
    maximum_selected_receptor: f64,
    penalty_tolerance: f64,
    epsilon: f64,
}

fn plain_norm3(v: [f64; 3]) -> f64 {
    (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt()
}

fn torch_norm3_vec(v: [f64; 3]) -> f64 {
    v[2].mul_add(v[2], v[1].mul_add(v[1], v[0] * v[0])).sqrt()
}

fn add3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

fn sub3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn scale3(v: [f64; 3], s: f64) -> [f64; 3] {
    [v[0] * s, v[1] * s, v[2] * s]
}

fn dot3(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn cross_plain3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

fn mean3(coords: &[[f64; 3]]) -> [f64; 3] {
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

fn penalty_direction(
    coords: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    overlap_scale: f64,
    epsilon: f64,
) -> (f64, [f64; 3]) {
    let mut penalty = 0.0f64;
    let mut direction = [0.0f64; 3];
    let mut start = 0usize;
    while start < rec_coords.len() {
        let stop = (start + RECEPTOR_CHUNK).min(rec_coords.len());
        let mut chunk_penalty = 0.0f64;
        let mut chunk_dir = [0.0f64; 3];
        for i in 0..coords.len() {
            for j in start..stop {
                let dx = coords[i][0] - rec_coords[j][0];
                let dy = coords[i][1] - rec_coords[j][1];
                let dz = coords[i][2] - rec_coords[j][2];
                let mut distance = (dx * dx + dy * dy + dz * dz).sqrt();
                if distance < epsilon {
                    distance = epsilon;
                }
                let cutoff = overlap_scale * (lig_radii[i] + rec_radii[j]);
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
    (penalty, direction)
}

fn max_penetration_direction(
    coords: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    overlap_scale: f64,
    epsilon: f64,
) -> [f64; 3] {
    let mut best_penetration = -1.0f64;
    let mut best_ligand_index = 0usize;
    let mut best_receptor_index = 0usize;
    let mut best_delta = [0.0f64; 3];
    let mut best_distance = epsilon;
    let mut start = 0usize;
    while start < rec_coords.len() {
        let stop = (start + RECEPTOR_CHUNK).min(rec_coords.len());
        let receptor_count = stop - start;
        let mut chunk_best = -1.0f64;
        let mut chunk_lig = 0usize;
        let mut chunk_rec = 0usize;
        let mut chunk_delta = [0.0f64; 3];
        let mut chunk_distance = epsilon;
        for i in 0..coords.len() {
            for j in start..stop {
                let dx = coords[i][0] - rec_coords[j][0];
                let dy = coords[i][1] - rec_coords[j][1];
                let dz = coords[i][2] - rec_coords[j][2];
                let mut distance = (dx * dx + dy * dy + dz * dz).sqrt();
                if distance < epsilon {
                    distance = epsilon;
                }
                let cutoff = overlap_scale * (lig_radii[i] + rec_radii[j]);
                let penetration = (cutoff - distance).max(0.0);
                let receptor_local = j - start;
                let flat_index = i * receptor_count + receptor_local;
                let best_flat = chunk_lig * receptor_count + chunk_rec;
                if chunk_best < 0.0
                    || penetration > chunk_best
                    || (penetration == chunk_best && flat_index < best_flat)
                {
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
        return [0.0, 0.0, 0.0];
    }
    if plain_norm3(best_delta) > epsilon {
        return [
            best_delta[0] / best_distance,
            best_delta[1] / best_distance,
            best_delta[2] / best_distance,
        ];
    }
    let signed_axis = (best_ligand_index * 131 + best_receptor_index) % 6;
    let mut direction = [0.0f64; 3];
    direction[signed_axis / 2] = if signed_axis % 2 == 0 { 1.0 } else { -1.0 };
    direction
}

fn rotation_torque(
    coords: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    overlap_scale: f64,
    epsilon: f64,
) -> [f64; 3] {
    let centroid = mean3(coords);
    let levers: Vec<[f64; 3]> = coords.iter().map(|p| sub3(*p, centroid)).collect();
    let mut torque = [0.0f64; 3];
    let mut start = 0usize;
    while start < rec_coords.len() {
        let stop = (start + RECEPTOR_CHUNK).min(rec_coords.len());
        for i in 0..coords.len() {
            for j in start..stop {
                let delta = sub3(coords[i], rec_coords[j]);
                let mut distance = plain_norm3(delta);
                if distance < epsilon {
                    distance = epsilon;
                }
                let cutoff = overlap_scale * (lig_radii[i] + rec_radii[j]);
                let penetration = (cutoff - distance).max(0.0);
                let factor = penetration.powi(3) / distance;
                let force = scale3(delta, factor);
                let t = cross_plain3(levers[i], force);
                torque[0] += t[0];
                torque[1] += t[1];
                torque[2] += t[2];
            }
        }
        start = stop;
    }
    torque
}

fn rotate_about_centroid(coords: &[[f64; 3]], rotation_vector: [f64; 3], epsilon: f64) -> Vec<[f64; 3]> {
    let centroid = mean3(coords);
    let angle = plain_norm3(rotation_vector);
    if angle <= epsilon {
        return coords.to_vec();
    }
    let axis = scale3(rotation_vector, 1.0 / angle);
    let cosine = angle.cos();
    let sine = angle.sin();
    let one_minus = 1.0 - cosine;
    coords
        .iter()
        .map(|p| {
            let rel = sub3(*p, centroid);
            let cross = cross_plain3(axis, rel);
            let dot = dot3(rel, axis);
            add3(
                centroid,
                [
                    rel[0] * cosine + cross[0] * sine + axis[0] * dot * one_minus,
                    rel[1] * cosine + cross[1] * sine + axis[1] * dot * one_minus,
                    rel[2] * cosine + cross[2] * sine + axis[2] * dot * one_minus,
                ],
            )
        })
        .collect()
}

#[derive(Clone)]
struct RigidResult {
    coords: Vec<[f64; 3]>,
    initial_penalty: f64,
    final_penalty: f64,
    initial_centroid: f64,
    final_centroid: f64,
    accepted_steps: usize,
    accepted_translation_steps: usize,
    accepted_rotation_steps: usize,
    line_search_count: usize,
    fallback_count: usize,
    total_shift: [f64; 3],
    total_rotation_vector: [f64; 3],
    total_rotation_path: f64,
}

fn run_v2(
    coords_in: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    cfg: &V2Config,
    max_steps: usize,
) -> RigidResult {
    let mut coords = coords_in.to_vec();
    let (initial_penalty, _) = penalty_direction(
        &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
    );
    let mut total_shift = [0.0f64; 3];
    let mut accepted = 0usize;
    let mut line_count = 0usize;
    let mut fallback_count = 0usize;
    for _ in 0..max_steps {
        let (penalty, aggregate_direction) = penalty_direction(
            &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
        );
        if penalty <= cfg.penalty_tolerance {
            break;
        }
        let remaining = cfg.maximum_total_translation - torch_norm3_vec(total_shift);
        if remaining <= cfg.minimum_step {
            break;
        }
        let mut directions: Vec<[f64; 3]> = Vec::new();
        let agg_norm = torch_norm3_vec(aggregate_direction);
        if agg_norm > cfg.epsilon {
            directions.push(scale3(aggregate_direction, 1.0 / agg_norm));
        }
        let mut fallback = max_penetration_direction(
            &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
        );
        let fallback_norm = torch_norm3_vec(fallback);
        if fallback_norm > cfg.epsilon {
            fallback = scale3(fallback, 1.0 / fallback_norm);
            let same = !directions.is_empty()
                && (0..3).all(|k| {
                    (directions[0][k] - fallback[k]).abs() <= 1.0e-12
                });
            if !same {
                directions.push(fallback);
            }
        }
        if directions.is_empty() {
            break;
        }
        let base_step = cfg.maximum_step.min(remaining);
        let mut best: Option<(f64, usize, usize, Vec<[f64; 3]>, [f64; 3])> = None;
        for (direction_index, direction) in directions.iter().enumerate() {
            let mut step_size = base_step;
            for backtracking_index in 0..cfg.maximum_backtracking {
                if step_size < cfg.minimum_step {
                    break;
                }
                let step = scale3(*direction, step_size);
                let trial_shift = add3(total_shift, step);
                if torch_norm3_vec(trial_shift) > cfg.maximum_total_translation + cfg.epsilon {
                    step_size *= 0.5;
                    continue;
                }
                let trial: Vec<[f64; 3]> = coords
                    .iter()
                    .map(|p| add3(*p, step))
                    .collect();
                let (trial_penalty, _) = penalty_direction(
                    &trial, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
                );
                line_count += 1;
                let replace = match &best {
                    None => true,
                    Some((bp, bd, bb, _, _)) => {
                        trial_penalty < *bp
                            || (trial_penalty == *bp
                                && (direction_index < *bd
                                    || (direction_index == *bd && backtracking_index < *bb)))
                    }
                };
                if replace {
                    best = Some((
                        trial_penalty,
                        direction_index,
                        backtracking_index,
                        trial,
                        trial_shift,
                    ));
                }
                step_size *= 0.5;
            }
        }
        let required = cfg.penalty_tolerance.max(penalty.abs() * 1.0e-12);
        match best {
            Some((best_penalty, dir_idx, _, best_coords, best_shift))
                if best_penalty <= penalty - required =>
            {
                coords = best_coords;
                total_shift = best_shift;
                accepted += 1;
                if dir_idx > 0 {
                    fallback_count += 1;
                }
            }
            _ => break,
        }
    }
    let (final_penalty, _) = penalty_direction(
        &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
    );
    RigidResult {
        coords,
        initial_penalty,
        final_penalty,
        initial_centroid: 0.0,
        final_centroid: 0.0,
        accepted_steps: accepted,
        accepted_translation_steps: accepted,
        accepted_rotation_steps: 0,
        line_search_count: line_count,
        fallback_count,
        total_shift,
        total_rotation_vector: [0.0; 3],
        total_rotation_path: 0.0,
    }
}

fn run_v3(
    coords_in: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    cfg: &V3Config,
    max_steps: usize,
    pocket_center: [f64; 3],
    maximum_centroid_offset: f64,
) -> RigidResult {
    let mut coords = coords_in.to_vec();
    let (initial_penalty, _) = penalty_direction(
        &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
    );
    let initial_centroid = torch_norm3_vec(sub3(mean3(&coords), pocket_center));
    let mut total_shift = [0.0f64; 3];
    let mut total_rotation_vector = [0.0f64; 3];
    let mut total_rotation_path = 0.0f64;
    let mut accepted = 0usize;
    let mut accepted_rotation = 0usize;
    let mut line_count = 0usize;
    let mut fallback_count = 0usize;
    for _ in 0..max_steps {
        let (penalty, aggregate_direction) = penalty_direction(
            &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
        );
        if penalty <= cfg.penalty_tolerance {
            break;
        }
        let remaining_translation = cfg.maximum_total_translation - torch_norm3_vec(total_shift);
        let remaining_rotation = cfg.maximum_total_rotation - total_rotation_path;
        if remaining_translation <= cfg.minimum_step
            && remaining_rotation <= cfg.minimum_rotation_step
        {
            break;
        }
        let mut directions: Vec<[f64; 3]> = Vec::new();
        let agg_norm = torch_norm3_vec(aggregate_direction);
        if agg_norm > cfg.epsilon {
            directions.push(scale3(aggregate_direction, 1.0 / agg_norm));
        }
        let mut fallback = max_penetration_direction(
            &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
        );
        let fallback_norm = torch_norm3_vec(fallback);
        if fallback_norm > cfg.epsilon {
            fallback = scale3(fallback, 1.0 / fallback_norm);
            let same = !directions.is_empty()
                && (0..3).all(|k| {
                    (directions[0][k] - fallback[k]).abs() <= 1.0e-12
                });
            if !same {
                directions.push(fallback);
            }
        }
        let mut best: Option<(
            f64,
            usize,
            usize,
            Vec<[f64; 3]>,
            [f64; 3],
            [f64; 3],
            f64,
        )> = None;
        if remaining_translation > cfg.minimum_step {
            let base_step = cfg.maximum_step.min(remaining_translation);
            for (direction_index, direction) in directions.iter().enumerate() {
                let mut step_size = base_step;
                for backtracking_index in 0..cfg.maximum_backtracking {
                    if step_size < cfg.minimum_step {
                        break;
                    }
                    let step = scale3(*direction, step_size);
                    let trial_shift = add3(total_shift, step);
                    if torch_norm3_vec(trial_shift)
                        > cfg.maximum_total_translation + cfg.epsilon
                    {
                        step_size *= 0.5;
                        continue;
                    }
                    let trial: Vec<[f64; 3]> =
                        coords.iter().map(|p| add3(*p, step)).collect();
                    let trial_centroid =
                        torch_norm3_vec(sub3(mean3(&trial), pocket_center));
                    if trial_centroid > maximum_centroid_offset + cfg.epsilon {
                        step_size *= 0.5;
                        continue;
                    }
                    let (trial_penalty, _) = penalty_direction(
                        &trial,
                        lig_radii,
                        rec_coords,
                        rec_radii,
                        cfg.overlap_scale,
                        cfg.epsilon,
                    );
                    line_count += 1;
                    let replace = match &best {
                        None => true,
                        Some((bp, bd, bb, _, _, _, _)) => {
                            trial_penalty < *bp
                                || (trial_penalty == *bp
                                    && (direction_index < *bd
                                        || (direction_index == *bd
                                            && backtracking_index < *bb)))
                        }
                    };
                    if replace {
                        best = Some((
                            trial_penalty,
                            direction_index,
                            backtracking_index,
                            trial,
                            trial_shift,
                            total_rotation_vector,
                            total_rotation_path,
                        ));
                    }
                    step_size *= 0.5;
                }
            }
        }
        let required = cfg.penalty_tolerance.max(penalty.abs() * 1.0e-12);
        let translation_improves = matches!(
            &best,
            Some((bp, _, _, _, _, _, _)) if *bp <= penalty - required
        );
        let torque = rotation_torque(
            &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
        );
        let torque_norm = torch_norm3_vec(torque);
        if !translation_improves
            && torque_norm > cfg.epsilon
            && remaining_rotation > cfg.minimum_rotation_step
            && accepted_rotation < cfg.maximum_rotation_steps
        {
            let rotation_axis = scale3(torque, 1.0 / torque_norm);
            let rotation_required = required.max(
                penalty.abs() * cfg.minimum_rotation_relative_reduction,
            );
            let mut angle = cfg.maximum_rotation_step.min(remaining_rotation);
            for backtracking_index in 0..cfg.maximum_backtracking {
                if angle < cfg.minimum_rotation_step {
                    break;
                }
                let rotation_step = scale3(rotation_axis, angle);
                let trial = rotate_about_centroid(&coords, rotation_step, cfg.epsilon);
                let (trial_penalty, _) = penalty_direction(
                    &trial, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
                );
                line_count += 1;
                let rotation_vector_new = add3(total_rotation_vector, rotation_step);
                let rotation_path_new = total_rotation_path + angle;
                let replace = match &best {
                    None => true,
                    Some((bp, bd, bb, _, _, _, _)) => {
                        trial_penalty < *bp
                            || (trial_penalty == *bp
                                && (2usize < *bd
                                    || (2usize == *bd
                                        && backtracking_index < *bb)))
                    }
                };
                if trial_penalty <= penalty - rotation_required && replace {
                    best = Some((
                        trial_penalty,
                        2,
                        backtracking_index,
                        trial,
                        total_shift,
                        rotation_vector_new,
                        rotation_path_new,
                    ));
                }
                angle *= 0.5;
            }
        }
        match best {
            Some((
                best_penalty,
                dir_idx,
                _,
                best_coords,
                best_shift,
                best_rot_vec,
                best_rot_path,
            )) if best_penalty <= penalty - required => {
                coords = best_coords;
                total_shift = best_shift;
                total_rotation_vector = best_rot_vec;
                total_rotation_path = best_rot_path;
                accepted += 1;
                if dir_idx == 2 {
                    accepted_rotation += 1;
                }
                if dir_idx == 1 {
                    fallback_count += 1;
                }
            }
            _ => break,
        }
    }
    let (final_penalty, _) = penalty_direction(
        &coords, lig_radii, rec_coords, rec_radii, cfg.overlap_scale, cfg.epsilon,
    );
    let final_centroid = torch_norm3_vec(sub3(mean3(&coords), pocket_center));
    RigidResult {
        coords,
        initial_penalty,
        final_penalty,
        initial_centroid,
        final_centroid,
        accepted_steps: accepted,
        accepted_translation_steps: accepted - accepted_rotation,
        accepted_rotation_steps: accepted_rotation,
        line_search_count: line_count,
        fallback_count,
        total_shift,
        total_rotation_vector,
        total_rotation_path,
    }
}

#[derive(Clone)]
struct V6Result {
    selected: RigidResult,
    v2: RigidResult,
    v3: Option<RigidResult>,
    clearance: Option<RigidResult>,
    lane: &'static str,
    selection_reason: &'static str,
    baseline_duplicate: bool,
    clearance_evaluated: bool,
    clearance_selected: bool,
    baseline_penalty: f64,
    clearance_initial_penalty: Option<f64>,
    clearance_final_penalty: Option<f64>,
}

fn coords_equal_bits(a: &[[f64; 3]], b: &[[f64; 3]]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b.iter()).all(|(x, y)| {
        x[0].to_bits() == y[0].to_bits()
            && x[1].to_bits() == y[1].to_bits()
            && x[2].to_bits() == y[2].to_bits()
    })
}

fn run_v6(
    coords: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    v2_cfg: &V2Config,
    v3_cfg: &V3Config,
    clearance_cfg: &V3Config,
    max_steps: usize,
    pocket_center: [f64; 3],
    pocket_radius: f64,
    is_v3: bool,
) -> V6Result {
    let v2 = run_v2(coords, lig_radii, rec_coords, rec_radii, v2_cfg, max_steps);
    if !is_v3 {
        return V6Result {
            selected: v2.clone(),
            v2,
            v3: None,
            clearance: None,
            lane: "translation_v2",
            selection_reason: "",
            baseline_duplicate: false,
            clearance_evaluated: false,
            clearance_selected: false,
            baseline_penalty: 0.0,
            clearance_initial_penalty: None,
            clearance_final_penalty: None,
        };
    }
    let v3 = run_v3(
        coords,
        lig_radii,
        rec_coords,
        rec_radii,
        v3_cfg,
        max_steps,
        pocket_center,
        v3_cfg.maximum_centroid_offset.min(pocket_radius),
    );
    let baseline_duplicate = coords_equal_bits(&v2.coords, &v3.coords);
    let baseline_penalty = v3.final_penalty;
    let clearance_evaluated = baseline_duplicate || baseline_penalty <= NEAR_CLEAR_PENALTY;
    let mut clearance: Option<RigidResult> = None;
    let mut clearance_selected = false;
    let mut clearance_initial_penalty = None;
    let mut clearance_final_penalty = None;
    let mut selection_reason = "baseline_v3_retained";
    let mut lane = "translation_rotation_v3";
    let mut selected = v3.clone();
    if clearance_evaluated {
        let clearance_result = run_v3(
            coords,
            lig_radii,
            rec_coords,
            rec_radii,
            clearance_cfg,
            max_steps,
            pocket_center,
            clearance_cfg.maximum_centroid_offset.min(pocket_radius),
        );
        clearance_initial_penalty = Some(clearance_result.initial_penalty);
        clearance_final_penalty = Some(clearance_result.final_penalty);
        clearance_selected = baseline_duplicate
            || clearance_result.final_penalty < clearance_result.initial_penalty;
        if clearance_selected {
            selected = clearance_result.clone();
            selection_reason = if baseline_duplicate {
                "v2_duplicate_clearance_rescue"
            } else {
                "near_clear_clearance_objective_reduction"
            };
            lane = "translation_rotation_v5_clearance_rescue";
        }
        clearance = Some(clearance_result);
    }
    V6Result {
        selected,
        v2,
        v3: Some(v3),
        clearance,
        lane,
        selection_reason,
        baseline_duplicate,
        clearance_evaluated,
        clearance_selected,
        baseline_penalty,
        clearance_initial_penalty,
        clearance_final_penalty,
    }
}

fn receptor_penalty_by_atom(
    coords: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    epsilon: f64,
    overlap_scale: f64,
) -> Vec<f64> {
    let mut per_atom = Vec::with_capacity(coords.len());
    for i in 0..coords.len() {
        let mut total = 0.0f64;
        for j in 0..rec_coords.len() {
            let raw = dist_torch(coords[i], rec_coords[j]);
            let distance = if raw > epsilon { raw } else { epsilon };
            let cutoff = overlap_scale * (lig_radii[i] + rec_radii[j]);
            let overlap = (cutoff - distance).max(0.0);
            total += quartic(overlap);
        }
        per_atom.push(total);
    }
    per_atom
}

fn internal_pair_penalties(
    coords: &[[f64; 3]],
    internal_first: &[i64],
    internal_second: &[i64],
    lig_radii: &[f64],
    epsilon: f64,
    overlap_scale: f64,
) -> Vec<f64> {
    let mut out = Vec::with_capacity(internal_first.len());
    for k in 0..internal_first.len() {
        let i = internal_first[k] as usize;
        let j = internal_second[k] as usize;
        let raw = dist_torch(coords[i], coords[j]);
        let distance = if raw > epsilon { raw } else { epsilon };
        let cutoff = overlap_scale * (lig_radii[i] + lig_radii[j]);
        let overlap = (cutoff - distance).max(0.0);
        out.push(quartic(overlap));
    }
    out
}

fn v7_objective(
    coords: &[[f64; 3]],
    lig_radii: &[f64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    internal_first: &[i64],
    internal_second: &[i64],
    cfg: &V7Config,
) -> (f64, f64, f64, Vec<f64>, Vec<f64>) {
    let per_atom = receptor_penalty_by_atom(
        coords,
        lig_radii,
        rec_coords,
        rec_radii,
        cfg.epsilon,
        cfg.receptor_overlap_scale,
    );
    let per_pair = internal_pair_penalties(
        coords,
        internal_first,
        internal_second,
        lig_radii,
        cfg.epsilon,
        cfg.internal_overlap_scale,
    );
    let mut receptor = 0.0f64;
    for v in &per_atom {
        receptor += *v;
    }
    let mut internal = 0.0f64;
    for v in &per_pair {
        internal += *v;
    }
    let combined = receptor + cfg.internal_overlap_weight * internal;
    (receptor, internal, combined, per_atom, per_pair)
}

fn rotated_subtree(
    coords: &[[f64; 3]],
    parent: usize,
    rotor: usize,
    indices: &[i64],
    delta: f64,
) -> Result<Vec<[f64; 3]>, String> {
    let origin = coords[parent];
    let axis_vec = sub3(coords[rotor], origin);
    let norm = dist_torch(coords[rotor], origin);
    if !norm.is_finite() || norm <= 0.0 {
        return Err("torsion-contact central bond is degenerate".to_string());
    }
    let axis = scale3(axis_vec, 1.0 / norm);
    let cosine = delta.cos();
    let sine = delta.sin();
    let one_minus = 1.0 - cosine;
    let mut result = coords.to_vec();
    for &raw_index in indices {
        if raw_index < 0 || raw_index as usize >= coords.len() {
            return Err("subtree index out of range".to_string());
        }
        let idx = raw_index as usize;
        let vector = sub3(coords[idx], origin);
        let cross = [
            axis[1].mul_add(vector[2], -(axis[2] * vector[1])),
            axis[2].mul_add(vector[0], -(axis[0] * vector[2])),
            axis[0].mul_add(vector[1], -(axis[1] * vector[0])),
        ];
        let dot = vector[0] * axis[0] + vector[1] * axis[1] + vector[2] * axis[2];
        let rotated = [
            vector[0] * cosine + cross[0] * sine + dot * axis[0] * one_minus,
            vector[1] * cosine + cross[1] * sine + dot * axis[1] * one_minus,
            vector[2] * cosine + cross[2] * sine + dot * axis[2] * one_minus,
        ];
        result[idx] = add3(origin, rotated);
    }
    Ok(result)
}

fn normalized_angle(value: f64) -> f64 {
    value.sin().atan2(value.cos())
}

#[derive(Clone)]
struct V7Move {
    rotor: i64,
    delta: f64,
    receptor: f64,
    internal: f64,
    combined: f64,
}

#[derive(Clone)]
struct PoseOutput {
    final_coords: Vec<[f64; 3]>,
    baseline_coords: Vec<[f64; 3]>,
    optimized_coords: Vec<[f64; 3]>,
    final_angles: Vec<f64>,
    optimized_angles: Vec<f64>,
    v6: V6Result,
    source_receptor: f64,
    source_internal: f64,
    source_combined: f64,
    baseline_receptor: f64,
    baseline_internal: f64,
    baseline_combined: f64,
    optimized_receptor: f64,
    optimized_internal: f64,
    optimized_combined: f64,
    final_receptor: f64,
    final_internal: f64,
    final_combined: f64,
    torsion_evaluated: bool,
    torsion_variant_available: bool,
    torsion_selected: bool,
    torsion_skip_reason: &'static str,
    selection_reason: &'static str,
    torsion_step_budget: usize,
    evaluated_torsion_steps: usize,
    accepted_torsion_steps: usize,
    torsion_trial_count: usize,
    evaluation_count: usize,
    total_torsion_path: f64,
    stopped_unreachable: bool,
    moves: Vec<V7Move>,
}

#[allow(clippy::too_many_arguments)]
fn run_v7_pose(
    proposal_coords: &[[f64; 3]],
    proposal_angles: &[f64],
    lig_radii: &[f64],
    internal_first: &[i64],
    internal_second: &[i64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    parent: &[i64],
    rotor_indices: &[i64],
    descendants: &[Vec<i64>],
    cross_pairs: &[Vec<i64>],
    v2_cfg: &V2Config,
    v3_cfg: &V3Config,
    clearance_cfg: &V3Config,
    v7_cfg: &V7Config,
    pocket_center: [f64; 3],
    pocket_radius: f64,
    max_steps: usize,
    is_v3: bool,
    torsion_eligible: bool,
) -> Result<PoseOutput, String> {
    let baseline_steps_limit = max_steps.min(v7_cfg.maximum_baseline_v6_steps);
    let v6 = run_v6(
        proposal_coords,
        lig_radii,
        rec_coords,
        rec_radii,
        v2_cfg,
        v3_cfg,
        clearance_cfg,
        baseline_steps_limit,
        pocket_center,
        pocket_radius,
        is_v3,
    );
    let baseline_coords = v6.selected.coords.clone();
    let baseline_angles = proposal_angles.to_vec();
    let (source_receptor, source_internal, source_combined, _, _) = v7_objective(
        proposal_coords,
        lig_radii,
        rec_coords,
        rec_radii,
        internal_first,
        internal_second,
        v7_cfg,
    );
    let (
        baseline_receptor,
        baseline_internal,
        baseline_combined,
        mut receptor_by_atom,
        mut internal_by_pair,
    ) = v7_objective(
        &baseline_coords,
        lig_radii,
        rec_coords,
        rec_radii,
        internal_first,
        internal_second,
        v7_cfg,
    );
    let mut coordinates = baseline_coords.clone();
    let mut torsion_angles = baseline_angles.clone();
    let mut current_receptor = baseline_receptor;
    let mut current_internal = baseline_internal;
    let mut current_combined = baseline_combined;
    let mut evaluation_count = 2usize;
    let mut torsion_trial_count = 0usize;
    let mut total_torsion_path = 0.0f64;
    let mut accepted_moves: Vec<V7Move> = Vec::new();
    let baseline_steps = v6.selected.accepted_steps;
    let remaining_steps = max_steps.saturating_sub(baseline_steps);
    let torsion_step_budget = v7_cfg.maximum_torsion_steps.min(remaining_steps);
    let selection_window_reachable = baseline_receptor
        + (torsion_step_budget as f64) * v7_cfg.penalty_tolerance
        >= v7_cfg.minimum_selected_receptor;
    let (torsion_skip_reason, torsion_evaluated) = if !torsion_eligible {
        ("not_v3_variant", false)
    } else if rotor_indices.is_empty() {
        ("no_authority_rotor", false)
    } else if torsion_step_budget == 0 {
        ("no_remaining_torsion_step_budget", false)
    } else if current_combined <= v7_cfg.penalty_tolerance {
        ("objective_at_or_below_tolerance", false)
    } else if !selection_window_reachable {
        (
            "selection_window_unreachable_under_receptor_nonincrease",
            false,
        )
    } else {
        ("none", true)
    };
    let mut stopped_unreachable = false;
    if torsion_evaluated {
        for _ in 0..torsion_step_budget {
            let mut prioritized: Vec<(f64, i64)> = Vec::with_capacity(rotor_indices.len());
            for (rpos, &rotor) in rotor_indices.iter().enumerate() {
                let desc = &descendants[rpos];
                let mut receptor_sum = 0.0f64;
                for &idx in desc {
                    receptor_sum += receptor_by_atom[idx as usize];
                }
                let pairs = &cross_pairs[rpos];
                let mut internal_sum = 0.0f64;
                for &pidx in pairs {
                    internal_sum += internal_by_pair[pidx as usize];
                }
                let priority =
                    receptor_sum + v7_cfg.internal_overlap_weight * internal_sum;
                prioritized.push((-priority, rotor));
            }
            prioritized.sort_by(|a, b| {
                a.0.partial_cmp(&b.0)
                    .unwrap_or(std::cmp::Ordering::Equal)
                    .then_with(|| a.1.cmp(&b.1))
            });
            prioritized.truncate(v7_cfg.maximum_torsions_evaluated);
            let evaluated_rotors: Vec<i64> = prioritized.iter().map(|row| row.1).collect();
            let mut best: Option<(
                f64,
                f64,
                f64,
                i64,
                usize,
                f64,
                Vec<[f64; 3]>,
                Vec<f64>,
                Vec<f64>,
                Vec<f64>,
            )> = None;
            let mut step = v7_cfg.maximum_torsion_step;
            for _backtracking in 0..v7_cfg.maximum_backtracking {
                if step + v7_cfg.penalty_tolerance < v7_cfg.minimum_torsion_step {
                    break;
                }
                if total_torsion_path + step
                    > v7_cfg.maximum_total_torsion_path + v7_cfg.penalty_tolerance
                {
                    step *= 0.5;
                    continue;
                }
                for &rotor in &evaluated_rotors {
                    let rotor_usize = rotor as usize;
                    let parent_index = parent[rotor_usize];
                    if parent_index < 0 {
                        return Err("torsion-contact central bond is degenerate".to_string());
                    }
                    for (sign_order, sign) in [(0usize, -1.0f64), (1usize, 1.0f64)] {
                        let delta = sign * step;
                        let candidate = rotated_subtree(
                            &coordinates,
                            parent_index as usize,
                            rotor_usize,
                            &descendants[rotor_indices
                                .iter()
                                .position(|&r| r == rotor)
                                .unwrap()],
                            delta,
                        )?;
                        let centroid_offset =
                            torch_norm3_vec(sub3(mean3(&candidate), pocket_center));
                        if centroid_offset
                            > v7_cfg.maximum_centroid_offset + v7_cfg.penalty_tolerance
                        {
                            continue;
                        }
                        let (receptor, internal, combined, cand_recept, cand_internal) =
                            v7_objective(
                                &candidate,
                                lig_radii,
                                rec_coords,
                                rec_radii,
                                internal_first,
                                internal_second,
                                v7_cfg,
                            );
                        evaluation_count += 1;
                        torsion_trial_count += 1;
                        if receptor > current_receptor + v7_cfg.penalty_tolerance
                            || combined
                                >= current_combined - v7_cfg.penalty_tolerance
                        {
                            continue;
                        }
                        let key = (combined, receptor, internal, rotor, sign_order);
                        let replace = match &best {
                            None => true,
                            Some(b) => {
                                key.0 < b.0
                                    || (key.0 == b.0
                                        && (key.1 < b.1
                                            || (key.1 == b.1
                                                && (key.2 < b.2
                                                    || (key.2 == b.2
                                                        && (key.3 < b.3
                                                            || (key.3 == b.3
                                                                && key.4 < b.4)))))))
                            }
                        };
                        if replace {
                            let mut next_angles = torsion_angles.clone();
                            next_angles[rotor_usize] = normalized_angle(
                                next_angles[rotor_usize] + delta,
                            );
                            best = Some((
                                combined,
                                receptor,
                                internal,
                                rotor,
                                sign_order,
                                delta,
                                candidate,
                                next_angles,
                                cand_recept,
                                cand_internal,
                            ));
                        }
                    }
                }
                if best.is_some() {
                    break;
                }
                step *= 0.5;
            }
            match best {
                None => break,
                Some((
                    combined,
                    receptor,
                    internal,
                    rotor,
                    _sign_order,
                    delta,
                    best_coords,
                    best_angles,
                    best_recept,
                    best_internal,
                )) => {
                    current_combined = combined;
                    current_receptor = receptor;
                    current_internal = internal;
                    coordinates = best_coords;
                    torsion_angles = best_angles;
                    receptor_by_atom = best_recept;
                    internal_by_pair = best_internal;
                    total_torsion_path += delta.abs();
                    accepted_moves.push(V7Move {
                        rotor,
                        delta,
                        receptor,
                        internal,
                        combined,
                    });
                    let remaining_torsion_steps =
                        torsion_step_budget.saturating_sub(accepted_moves.len());
                    if current_receptor
                        + (remaining_torsion_steps as f64) * v7_cfg.penalty_tolerance
                        < v7_cfg.minimum_selected_receptor
                    {
                        stopped_unreachable = true;
                        break;
                    }
                }
            }
        }
    }
    let torsion_variant_available = !accepted_moves.is_empty();
    let optimized_coords = coordinates.clone();
    let optimized_angles = torsion_angles.clone();
    let optimized_receptor = current_receptor;
    let optimized_internal = current_internal;
    let optimized_combined = current_combined;
    let torsion_selected = torsion_variant_available
        && optimized_receptor >= v7_cfg.minimum_selected_receptor
        && optimized_receptor < v7_cfg.maximum_selected_receptor;
    let (
        final_coords,
        final_angles,
        final_receptor,
        final_internal,
        final_combined,
        selection_reason,
    ) = if torsion_selected {
        (
            optimized_coords.clone(),
            optimized_angles.clone(),
            optimized_receptor,
            optimized_internal,
            optimized_combined,
            "final_receptor_penalty_window_selected",
        )
    } else if torsion_variant_available {
        (
            baseline_coords.clone(),
            baseline_angles.clone(),
            baseline_receptor,
            baseline_internal,
            baseline_combined,
            "v6_retained_outside_final_receptor_penalty_window",
        )
    } else {
        (
            baseline_coords.clone(),
            baseline_angles.clone(),
            baseline_receptor,
            baseline_internal,
            baseline_combined,
            "v6_baseline_retained_no_torsion_objective_reduction",
        )
    };
    Ok(PoseOutput {
        final_coords,
        baseline_coords,
        optimized_coords,
        final_angles,
        optimized_angles,
        v6,
        source_receptor,
        source_internal,
        source_combined,
        baseline_receptor,
        baseline_internal,
        baseline_combined,
        optimized_receptor,
        optimized_internal,
        optimized_combined,
        final_receptor,
        final_internal,
        final_combined,
        torsion_evaluated,
        torsion_variant_available,
        torsion_selected,
        torsion_skip_reason,
        selection_reason,
        torsion_step_budget,
        evaluated_torsion_steps: accepted_moves.len(),
        accepted_torsion_steps: accepted_moves.len(),
        torsion_trial_count,
        evaluation_count,
        total_torsion_path,
        stopped_unreachable,
        moves: accepted_moves,
    })
}

struct Shared {
    lig_radii: Vec<f64>,
    internal_first: Vec<i64>,
    internal_second: Vec<i64>,
    rec_coords: Vec<[f64; 3]>,
    rec_radii: Vec<f64>,
    parent: Vec<i64>,
    rotor_indices: Vec<i64>,
    descendants: Vec<Vec<i64>>,
    cross_pairs: Vec<Vec<i64>>,
    pocket_center: [f64; 3],
    pocket_radius: f64,
    max_steps: usize,
    v2: V2Config,
    v3: V3Config,
    clearance: V3Config,
    v7: V7Config,
}

struct PoseInput {
    coords: Vec<[f64; 3]>,
    angles: Vec<f64>,
    is_v3: bool,
    torsion_eligible: bool,
}

fn read_v2_config(p: &[f64]) -> Result<V2Config, String> {
    if p.len() < 7 {
        return Err("v2_params length must be 7".to_string());
    }
    Ok(V2Config {
        overlap_scale: p[0],
        maximum_step: p[1],
        minimum_step: p[2],
        maximum_total_translation: p[3],
        maximum_backtracking: p[4] as usize,
        penalty_tolerance: p[5],
        epsilon: p[6],
    })
}

fn read_v3_config(p: &[f64]) -> Result<V3Config, String> {
    if p.len() < 13 {
        return Err("v3_params length must be 13".to_string());
    }
    Ok(V3Config {
        overlap_scale: p[0],
        maximum_step: p[1],
        minimum_step: p[2],
        maximum_total_translation: p[3],
        maximum_rotation_step: p[4],
        minimum_rotation_step: p[5],
        maximum_total_rotation: p[6],
        maximum_rotation_steps: p[7] as usize,
        minimum_rotation_relative_reduction: p[8],
        maximum_centroid_offset: p[9],
        maximum_backtracking: p[10] as usize,
        penalty_tolerance: p[11],
        epsilon: p[12],
    })
}

fn read_v7_config(p: &[f64]) -> Result<V7Config, String> {
    if p.len() < 15 {
        return Err("v7_params length must be 15".to_string());
    }
    Ok(V7Config {
        receptor_overlap_scale: p[0],
        internal_overlap_scale: p[1],
        internal_overlap_weight: p[2],
        maximum_baseline_v6_steps: p[3] as usize,
        maximum_torsions_evaluated: p[4] as usize,
        maximum_torsion_steps: p[5] as usize,
        maximum_backtracking: p[6] as usize,
        maximum_torsion_step: p[7],
        minimum_torsion_step: p[8],
        maximum_total_torsion_path: p[9],
        maximum_centroid_offset: p[10],
        minimum_selected_receptor: p[11],
        maximum_selected_receptor: p[12],
        penalty_tolerance: p[13],
        epsilon: p[14],
    })
}

fn batch_core(shared: &Shared, poses: &[PoseInput]) -> Result<Vec<PoseOutput>, String> {
    poses
        .par_iter()
        .map(|pose| {
            run_v7_pose(
                &pose.coords,
                &pose.angles,
                &shared.lig_radii,
                &shared.internal_first,
                &shared.internal_second,
                &shared.rec_coords,
                &shared.rec_radii,
                &shared.parent,
                &shared.rotor_indices,
                &shared.descendants,
                &shared.cross_pairs,
                &shared.v2,
                &shared.v3,
                &shared.clearance,
                &shared.v7,
                shared.pocket_center,
                shared.pocket_radius,
                shared.max_steps,
                pose.is_v3,
                pose.torsion_eligible,
            )
        })
        .collect()
}

fn rigid_dict<'py>(py: Python<'py>, r: &RigidResult) -> PyResult<&'py PyDict> {
    let d = PyDict::new(py);
    d.set_item("initial_penalty", r.initial_penalty)?;
    d.set_item("final_penalty", r.final_penalty)?;
    d.set_item("initial_centroid", r.initial_centroid)?;
    d.set_item("final_centroid", r.final_centroid)?;
    d.set_item("accepted_steps", r.accepted_steps)?;
    d.set_item("accepted_translation_steps", r.accepted_translation_steps)?;
    d.set_item("accepted_rotation_steps", r.accepted_rotation_steps)?;
    d.set_item("line_search_count", r.line_search_count)?;
    d.set_item("fallback_count", r.fallback_count)?;
    d.set_item("total_shift", r.total_shift.to_vec())?;
    d.set_item("total_rotation_vector", r.total_rotation_vector.to_vec())?;
    d.set_item("total_rotation_path", r.total_rotation_path)?;
    Ok(d)
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn p0_torsion_contact_batch_refine<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    torsion_angles: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    internal_first: PyReadonlyArray1<'py, i64>,
    internal_second: PyReadonlyArray1<'py, i64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    parent: PyReadonlyArray1<'py, i64>,
    rotor_indices: PyReadonlyArray1<'py, i64>,
    descendants: Vec<Vec<i64>>,
    cross_internal_pairs: Vec<Vec<i64>>,
    v3_mask: PyReadonlyArray1<'py, u8>,
    torsion_eligible_mask: PyReadonlyArray1<'py, u8>,
    pocket_center: PyReadonlyArray1<'py, f64>,
    pocket_radius: f64,
    max_steps: i64,
    v2_params: PyReadonlyArray1<'py, f64>,
    v3_params: PyReadonlyArray1<'py, f64>,
    clearance_params: PyReadonlyArray1<'py, f64>,
    v7_params: PyReadonlyArray1<'py, f64>,
) -> PyResult<&'py PyDict> {
    let coord_view = coordinates.as_array();
    if coord_view.ndim() != 3 || coord_view.shape()[2] != 3 {
        return Err(PyValueError::new_err("coordinates must have shape [P,L,3]"));
    }
    let pose_count = coord_view.shape()[0];
    let ligand_count = coord_view.shape()[1];
    let mut poses = Vec::with_capacity(pose_count);
    let angle_view = torsion_angles.as_array();
    if angle_view.ndim() != 2
        || angle_view.shape()[0] != pose_count
        || angle_view.shape()[1] != ligand_count
    {
        return Err(PyValueError::new_err("torsion_angles shape mismatch"));
    }
    for p in 0..pose_count {
        let mut coords = Vec::with_capacity(ligand_count);
        for l in 0..ligand_count {
            coords.push([
                coord_view[[p, l, 0]],
                coord_view[[p, l, 1]],
                coord_view[[p, l, 2]],
            ]);
        }
        let angles: Vec<f64> = (0..ligand_count)
            .map(|l| angle_view[[p, l]])
            .collect();
        poses.push(PoseInput {
            coords,
            angles,
            is_v3: v3_mask.as_array()[p] != 0,
            torsion_eligible: torsion_eligible_mask.as_array()[p] != 0,
        });
    }
    let pocket_slice = vec_f64(&pocket_center);
    if pocket_slice.len() != 3 {
        return Err(PyValueError::new_err("pocket_center must have length 3"));
    }
    let shared = Shared {
        lig_radii: vec_f64(&ligand_radii),
        internal_first: vec_i64(&internal_first),
        internal_second: vec_i64(&internal_second),
        rec_coords: coords2(receptor_coordinates, "receptor_coordinates")?,
        rec_radii: vec_f64(&receptor_radii),
        parent: vec_i64(&parent),
        rotor_indices: vec_i64(&rotor_indices),
        descendants,
        cross_pairs: cross_internal_pairs,
        pocket_center: [pocket_slice[0], pocket_slice[1], pocket_slice[2]],
        pocket_radius,
        max_steps: max_steps.max(0) as usize,
        v2: read_v2_config(&vec_f64(&v2_params)).map_err(PyValueError::new_err)?,
        v3: read_v3_config(&vec_f64(&v3_params)).map_err(PyValueError::new_err)?,
        clearance: read_v3_config(&vec_f64(&clearance_params))
            .map_err(PyValueError::new_err)?,
        v7: read_v7_config(&vec_f64(&v7_params)).map_err(PyValueError::new_err)?,
    };
    if shared.lig_radii.len() != ligand_count
        || shared.parent.len() != ligand_count
        || shared.rotor_indices.len() != shared.descendants.len()
        || shared.rotor_indices.len() != shared.cross_pairs.len()
    {
        return Err(PyValueError::new_err("batch structure length mismatch"));
    }
    let outputs = py
        .allow_threads(|| batch_core(&shared, &poses))
        .map_err(PyValueError::new_err)?;

    let mut final_flat = Vec::new();
    let mut baseline_flat = Vec::new();
    let mut optimized_flat = Vec::new();
    let mut final_angles_flat = Vec::new();
    let mut optimized_angles_flat = Vec::new();
    for out in &outputs {
        for row in &out.final_coords {
            final_flat.extend_from_slice(row);
        }
        for row in &out.baseline_coords {
            baseline_flat.extend_from_slice(row);
        }
        for row in &out.optimized_coords {
            optimized_flat.extend_from_slice(row);
        }
        final_angles_flat.extend_from_slice(&out.final_angles);
        optimized_angles_flat.extend_from_slice(&out.optimized_angles);
    }
    let final_arr: &PyArray3<f64> =
        PyArray1::from_vec(py, final_flat).reshape([pose_count, ligand_count, 3])?;
    let baseline_arr: &PyArray3<f64> =
        PyArray1::from_vec(py, baseline_flat).reshape([pose_count, ligand_count, 3])?;
    let optimized_arr: &PyArray3<f64> =
        PyArray1::from_vec(py, optimized_flat).reshape([pose_count, ligand_count, 3])?;
    let final_angles_arr: &PyArray2<f64> =
        PyArray1::from_vec(py, final_angles_flat).reshape([pose_count, ligand_count])?;
    let optimized_angles_arr: &PyArray2<f64> =
        PyArray1::from_vec(py, optimized_angles_flat).reshape([pose_count, ligand_count])?;
    let stats = pyo3::types::PyList::empty(py);
    for out in &outputs {
        let d = PyDict::new(py);
        d.set_item("v6_lane", out.v6.lane)?;
        d.set_item("v6_selection_reason", out.v6.selection_reason)?;
        d.set_item("baseline_duplicate", out.v6.baseline_duplicate)?;
        d.set_item("clearance_evaluated", out.v6.clearance_evaluated)?;
        d.set_item("clearance_selected", out.v6.clearance_selected)?;
        d.set_item("baseline_penalty", out.v6.baseline_penalty)?;
        d.set_item("clearance_initial_penalty", out.v6.clearance_initial_penalty)?;
        d.set_item("clearance_final_penalty", out.v6.clearance_final_penalty)?;
        d.set_item("v6_selected", rigid_dict(py, &out.v6.selected)?)?;
        d.set_item("v2", rigid_dict(py, &out.v6.v2)?)?;
        d.set_item(
            "v3",
            match &out.v6.v3 {
                Some(v) => Some(rigid_dict(py, v)?),
                None => None,
            },
        )?;
        d.set_item(
            "clearance",
            match &out.v6.clearance {
                Some(v) => Some(rigid_dict(py, v)?),
                None => None,
            },
        )?;
        d.set_item("source_receptor", out.source_receptor)?;
        d.set_item("source_internal", out.source_internal)?;
        d.set_item("source_combined", out.source_combined)?;
        d.set_item("baseline_receptor", out.baseline_receptor)?;
        d.set_item("baseline_internal", out.baseline_internal)?;
        d.set_item("baseline_combined", out.baseline_combined)?;
        d.set_item("optimized_receptor", out.optimized_receptor)?;
        d.set_item("optimized_internal", out.optimized_internal)?;
        d.set_item("optimized_combined", out.optimized_combined)?;
        d.set_item("final_receptor", out.final_receptor)?;
        d.set_item("final_internal", out.final_internal)?;
        d.set_item("final_combined", out.final_combined)?;
        d.set_item("torsion_evaluated", out.torsion_evaluated)?;
        d.set_item("torsion_variant_available", out.torsion_variant_available)?;
        d.set_item("torsion_selected", out.torsion_selected)?;
        d.set_item("torsion_skip_reason", out.torsion_skip_reason)?;
        d.set_item("selection_reason", out.selection_reason)?;
        d.set_item("torsion_step_budget", out.torsion_step_budget)?;
        d.set_item("evaluated_torsion_steps", out.evaluated_torsion_steps)?;
        d.set_item("accepted_torsion_steps", out.accepted_torsion_steps)?;
        d.set_item("torsion_trial_count", out.torsion_trial_count)?;
        d.set_item("evaluation_count", out.evaluation_count)?;
        d.set_item("total_torsion_path", out.total_torsion_path)?;
        d.set_item("stopped_unreachable", out.stopped_unreachable)?;
        let moves = pyo3::types::PyList::empty(py);
        for mv in &out.moves {
            moves.append((
                mv.rotor,
                mv.delta,
                mv.receptor,
                mv.internal,
                mv.combined,
            ))?;
        }
        d.set_item("moves", moves)?;
        stats.append(d)?;
    }
    let result = PyDict::new(py);
    result.set_item("final_coordinates", final_arr)?;
    result.set_item("baseline_coordinates", baseline_arr)?;
    result.set_item("optimized_coordinates", optimized_arr)?;
    result.set_item("final_torsion_angles", final_angles_arr)?;
    result.set_item("optimized_torsion_angles", optimized_angles_arr)?;
    result.set_item("stats", stats)?;
    Ok(result)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(p0_torsion_rotated_subtree, module)?)?;
    module.add_function(wrap_pyfunction!(p0_torsion_receptor_penalty_by_atom, module)?)?;
    module.add_function(wrap_pyfunction!(
        p0_torsion_internal_pair_penalties,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(p0_torsion_receptor_clearance, module)?)?;
    module.add_function(wrap_pyfunction!(p0_torsion_contact_batch_refine, module)?)?;
    module.add("TORSION_CONTACT_RUST_KERNEL_ID", TORSION_CONTACT_RUST_KERNEL_ID)?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Step 13-15 helper: V6 multi-pose batch refine used by interaction_refinement.
// ---------------------------------------------------------------------------

#[allow(clippy::too_many_arguments)]
pub(crate) fn interaction_batch_refine_py<'py>(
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
    let view = coordinates.as_array();
    if view.ndim() != 3 || view.shape()[2] != 3 {
        return Err(PyValueError::new_err("coordinates must have shape [P,L,3]"));
    }
    let pose_count = view.shape()[0];
    let ligand_count = view.shape()[1];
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
    let lig_radii = vec_f64(&ligand_radii);
    let rec_coords = coords2(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = vec_f64(&receptor_radii);
    let pocket_slice = vec_f64(&pocket_center);
    if pocket_slice.len() != 3 {
        return Err(PyValueError::new_err("pocket_center must have length 3"));
    }
    let pocket = [pocket_slice[0], pocket_slice[1], pocket_slice[2]];
    let v2 = read_v2_config(&vec_f64(&v2_params)).map_err(PyValueError::new_err)?;
    let v3 = read_v3_config(&vec_f64(&v3_params)).map_err(PyValueError::new_err)?;
    let clearance =
        read_v3_config(&vec_f64(&clearance_params)).map_err(PyValueError::new_err)?;
    let mask: Vec<bool> = v3_mask.as_array().iter().map(|v| *v != 0).collect();
    if lig_radii.len() != ligand_count || rec_radii.len() != rec_coords.len() || mask.len() != pose_count {
        return Err(PyValueError::new_err("batch length mismatch"));
    }
    let max_steps = max_steps.max(0) as usize;
    let results: Vec<V6Result> = poses
        .par_iter()
        .enumerate()
        .map(|(idx, coords)| {
            run_v6(
                coords,
                &lig_radii,
                &rec_coords,
                &rec_radii,
                &v2,
                &v3,
                &clearance,
                max_steps,
                pocket,
                pocket_radius,
                mask[idx],
            )
        })
        .collect();
    let mut flat = Vec::new();
    for result in &results {
        for row in &result.selected.coords {
            flat.extend_from_slice(row);
        }
    }
    let coords_arr: &PyArray3<f64> =
        PyArray1::from_vec(py, flat).reshape([pose_count, ligand_count, 3])?;
    let stats = pyo3::types::PyList::empty(py);
    for result in &results {
        let d = PyDict::new(py);
        d.set_item("v6_lane", result.lane)?;
        d.set_item("v6_selection_reason", result.selection_reason)?;
        d.set_item("baseline_duplicate", result.baseline_duplicate)?;
        d.set_item("clearance_evaluated", result.clearance_evaluated)?;
        d.set_item("clearance_selected", result.clearance_selected)?;
        d.set_item("baseline_penalty", result.baseline_penalty)?;
        d.set_item("clearance_initial_penalty", result.clearance_initial_penalty)?;
        d.set_item("clearance_final_penalty", result.clearance_final_penalty)?;
        d.set_item("selected", rigid_dict(py, &result.selected)?)?;
        d.set_item("v2", rigid_dict(py, &result.v2)?)?;
        d.set_item("v3", match &result.v3 { Some(v) => Some(rigid_dict(py, v)?), None => None })?;
        d.set_item("clearance", match &result.clearance { Some(v) => Some(rigid_dict(py, v)?), None => None })?;
        stats.append(d)?;
    }
    let out = PyDict::new(py);
    out.set_item("coordinates", coords_arr)?;
    out.set_item("stats", stats)?;
    Ok(out)
}
