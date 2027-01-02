//! Native batch kernels for the remaining pure-Python scoring and flex
//! sidechain hot paths (13-15-W3).
//!
//! Covers:
//!  * scorer_v1 receptor pair energy/contact/clash/H-bond batch terms
//!  * scorer_v1 ligand internal nonbonded vdW batch terms
//!  * flex_sidechains geometry deviation metrics batch
//!  * flex_sidechains rotamer batch clash/distance/energy metrics
//!  * app docking_scoring batch term normalization/validation and weighted sum
//!
//! All kernels are pure, validate shapes/finiteness fail-closed, and allocate
//! new NumPy outputs. Rayon is used for independent pose/rotamer batch lanes.
//! No network, filesystem or global mutable state is used.

use numpy::{PyArray1, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;
use std::collections::{HashMap, HashSet};

pub const SCORING_SIDECHAIN_BATCH_KERNELS_ID: &str =
    "betelgeuze.engine_v2.scoring_sidechain_batch_kernels/1.0.0";

fn invalid(message: impl Into<String>) -> PyErr {
    PyValueError::new_err(message.into())
}

fn copy_f64_1d(array: PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec<f64>> {
    let values = array
        .as_slice()
        .map_err(|_| invalid(format!("{name} must be contiguous")))?
        .to_vec();
    if values.iter().any(|value| !value.is_finite()) {
        return Err(invalid(format!("{name} must be finite")));
    }
    Ok(values)
}

fn copy_i64_1d(array: PyReadonlyArray1<'_, i64>, name: &str) -> PyResult<Vec<i64>> {
    array
        .as_slice()
        .map(|slice| slice.to_vec())
        .map_err(|_| invalid(format!("{name} must be contiguous")))
}

fn copy_i32_1d(array: PyReadonlyArray1<'_, i32>, name: &str) -> PyResult<Vec<i32>> {
    array
        .as_slice()
        .map(|slice| slice.to_vec())
        .map_err(|_| invalid(format!("{name} must be contiguous")))
}

fn copy_u8_1d(array: PyReadonlyArray1<'_, u8>, name: &str) -> PyResult<Vec<u8>> {
    array
        .as_slice()
        .map(|slice| slice.to_vec())
        .map_err(|_| invalid(format!("{name} must be contiguous")))
}

fn copy_rows2_f64(
    array: PyReadonlyArray2<'_, f64>,
    name: &str,
) -> PyResult<Vec<[f64; 3]>> {
    let view = array.as_array();
    if view.ncols() != 3 {
        return Err(invalid(format!("{name} must have shape [N,3]")));
    }
    let mut rows = Vec::with_capacity(view.nrows());
    for row in view.outer_iter() {
        let values = [row[0], row[1], row[2]];
        if values.iter().any(|value| !value.is_finite()) {
            return Err(invalid(format!("{name} must be finite")));
        }
        rows.push(values);
    }
    Ok(rows)
}

fn copy_batch3_f64(
    array: PyReadonlyArray3<'_, f64>,
    name: &str,
) -> PyResult<Vec<Vec<[f64; 3]>>> {
    let view = array.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(invalid(format!("{name} must have shape [P,N,3]")));
    }
    let mut poses = Vec::with_capacity(shape[0]);
    for pose_index in 0..shape[0] {
        let mut pose = Vec::with_capacity(shape[1]);
        for atom_index in 0..shape[1] {
            let values = [
                view[[pose_index, atom_index, 0]],
                view[[pose_index, atom_index, 1]],
                view[[pose_index, atom_index, 2]],
            ];
            if values.iter().any(|value| !value.is_finite()) {
                return Err(invalid(format!("{name} must be finite")));
            }
            pose.push(values);
        }
        poses.push(pose);
    }
    Ok(poses)
}

#[inline]
fn norm3(a: [f64; 3], b: [f64; 3]) -> f64 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    (dx * dx + dy * dy + dz * dz).sqrt()
}

#[inline]
fn sub3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

#[inline]
fn dot3(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline]
fn cross3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

#[inline]
fn lj_energy(eps_first: f64, eps_second: f64, sigma: f64, distance: f64) -> f64 {
    if distance <= 1.0e-8 {
        return 1.0e6;
    }
    let ratio = (sigma / distance).min(2.0);
    let sixth = ratio.powf(6.0);
    (eps_first * eps_second).sqrt() * (sixth * sixth - 2.0 * sixth)
}

#[inline]
fn hbond_reward(
    donor: [f64; 3],
    hydrogen: [f64; 3],
    acceptor: [f64; 3],
    max_distance: f64,
) -> f64 {
    let distance = norm3(hydrogen, acceptor);
    if distance > max_distance || distance <= 1.0e-8 {
        return 0.0;
    }
    let first = sub3(donor, hydrogen);
    let second = sub3(acceptor, hydrogen);
    let denom = norm3(first, [0.0, 0.0, 0.0]) * norm3(second, [0.0, 0.0, 0.0]);
    if denom <= 1.0e-12 {
        return 0.0;
    }
    let cosine = dot3(first, second) / denom;
    let angular = ((-cosine - 0.5) / 0.5).clamp(0.0, 1.0);
    let radial = (1.0 - distance / max_distance).max(0.0);
    angular * radial
}

fn cell_key(coordinate: [f64; 3], cell_size: f64) -> (i64, i64, i64) {
    (
        (coordinate[0] / cell_size).floor() as i64,
        (coordinate[1] / cell_size).floor() as i64,
        (coordinate[2] / cell_size).floor() as i64,
    )
}

#[pyfunction]
#[pyo3(signature = (
    pose_coordinates,
    receptor_coordinates,
    ligand_radii,
    receptor_radii,
    ligand_epsilons,
    receptor_epsilons,
    ligand_charges,
    receptor_charges,
    ligand_hydrophobic,
    receptor_hydrophobic,
    ligand_polar,
    ligand_acceptors,
    receptor_acceptors,
    ligand_donor_of_hydrogen,
    receptor_donor_of_hydrogen,
    pair_cutoff,
    dielectric,
    hbond_distance_max,
    polar_burial_distance,
    max_candidate_pairs
))]
fn scoring_batch_receptor_terms<'py>(
    py: Python<'py>,
    pose_coordinates: PyReadonlyArray3<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    ligand_epsilons: PyReadonlyArray1<'py, f64>,
    receptor_epsilons: PyReadonlyArray1<'py, f64>,
    ligand_charges: PyReadonlyArray1<'py, f64>,
    receptor_charges: PyReadonlyArray1<'py, f64>,
    ligand_hydrophobic: PyReadonlyArray1<'py, u8>,
    receptor_hydrophobic: PyReadonlyArray1<'py, u8>,
    ligand_polar: PyReadonlyArray1<'py, u8>,
    ligand_acceptors: PyReadonlyArray1<'py, u8>,
    receptor_acceptors: PyReadonlyArray1<'py, u8>,
    ligand_donor_of_hydrogen: PyReadonlyArray1<'py, i32>,
    receptor_donor_of_hydrogen: PyReadonlyArray1<'py, i32>,
    pair_cutoff: f64,
    dielectric: f64,
    hbond_distance_max: f64,
    polar_burial_distance: f64,
    max_candidate_pairs: i64,
) -> PyResult<(
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<i64>,
    &'py PyArray1<i64>,
    &'py PyArray1<f64>,
    &'py PyArray1<i64>,
    &'py PyArray1<i64>,
    &'py PyArray1<i64>,
)> {
    if !pair_cutoff.is_finite()
        || pair_cutoff <= 0.0
        || !dielectric.is_finite()
        || dielectric <= 0.0
        || !hbond_distance_max.is_finite()
        || hbond_distance_max <= 0.0
        || !polar_burial_distance.is_finite()
        || polar_burial_distance < 0.0
        || max_candidate_pairs <= 0
    {
        return Err(invalid("scoring receptor batch scalar parameter is invalid"));
    }
    let poses = copy_batch3_f64(pose_coordinates, "pose_coordinates")?;
    let receptor = copy_rows2_f64(receptor_coordinates, "receptor_coordinates")?;
    let l_radii = copy_f64_1d(ligand_radii, "ligand_radii")?;
    let r_radii = copy_f64_1d(receptor_radii, "receptor_radii")?;
    let l_eps = copy_f64_1d(ligand_epsilons, "ligand_epsilons")?;
    let r_eps = copy_f64_1d(receptor_epsilons, "receptor_epsilons")?;
    let l_charge = copy_f64_1d(ligand_charges, "ligand_charges")?;
    let r_charge = copy_f64_1d(receptor_charges, "receptor_charges")?;
    let l_hyd = copy_u8_1d(ligand_hydrophobic, "ligand_hydrophobic")?;
    let r_hyd = copy_u8_1d(receptor_hydrophobic, "receptor_hydrophobic")?;
    let l_polar = copy_u8_1d(ligand_polar, "ligand_polar")?;
    let l_acc = copy_u8_1d(ligand_acceptors, "ligand_acceptors")?;
    let r_acc = copy_u8_1d(receptor_acceptors, "receptor_acceptors")?;
    let l_donor = copy_i32_1d(ligand_donor_of_hydrogen, "ligand_donor_of_hydrogen")?;
    let r_donor = copy_i32_1d(receptor_donor_of_hydrogen, "receptor_donor_of_hydrogen")?;
    let ligand_count = l_radii.len();
    let receptor_count = receptor.len();
    if poses.iter().any(|pose| pose.len() != ligand_count) {
        return Err(invalid("pose_coordinates ligand dimension mismatch"));
    }
    if r_radii.len() != receptor_count
        || r_eps.len() != receptor_count
        || r_charge.len() != receptor_count
        || r_hyd.len() != receptor_count
        || r_acc.len() != receptor_count
        || r_donor.len() != receptor_count
        || l_eps.len() != ligand_count
        || l_charge.len() != ligand_count
        || l_hyd.len() != ligand_count
        || l_polar.len() != ligand_count
        || l_acc.len() != ligand_count
        || l_donor.len() != ligand_count
    {
        return Err(invalid("scoring receptor batch array length mismatch"));
    }
    if l_donor
        .iter()
        .any(|value| *value < -1 || *value >= ligand_count as i32)
        || r_donor
            .iter()
            .any(|value| *value < -1 || *value >= receptor_count as i32)
    {
        return Err(invalid("scoring donor index out of range"));
    }
    let mut cells: HashMap<(i64, i64, i64), Vec<usize>> = HashMap::new();
    for (index, coordinate) in receptor.iter().enumerate() {
        cells
            .entry(cell_key(*coordinate, pair_cutoff))
            .or_default()
            .push(index);
    }
    let results: Vec<Result<(f64, f64, f64, i64, i64, f64, i64, i64, i64), String>> =
        poses
            .par_iter()
            .map(|pose| {
                let mut typed_vdw_raw = 0.0f64;
                let mut electro_raw = 0.0f64;
                let mut hydrophobic_raw = 0.0f64;
                let mut hydrophobic_count = 0i64;
                let mut candidate_count = 0i64;
                let mut hbond_raw = 0.0f64;
                let mut hbond_count = 0i64;
                let mut buried = vec![false; ligand_count];
                let mut satisfied = vec![false; ligand_count];
                for ligand_index in 0..ligand_count {
                    let coordinate = pose[ligand_index];
                    let center = cell_key(coordinate, pair_cutoff);
                    for dx in -1..=1 {
                        for dy in -1..=1 {
                            for dz in -1..=1 {
                                let key = (center.0 + dx, center.1 + dy, center.2 + dz);
                                let Some(receptor_indices) = cells.get(&key) else {
                                    continue;
                                };
                                for receptor_index in receptor_indices {
                                    let ri = *receptor_index;
                                    candidate_count += 1;
                                    if candidate_count > max_candidate_pairs {
                                        return Err(
                                            "receptor candidate-pair capacity exceeded".into()
                                        );
                                    }
                                    let distance = norm3(coordinate, receptor[ri]);
                                    if distance > pair_cutoff {
                                        continue;
                                    }
                                    let sigma = l_radii[ligand_index] + r_radii[ri];
                                    typed_vdw_raw += lj_energy(
                                        l_eps[ligand_index],
                                        r_eps[ri],
                                        sigma,
                                        distance,
                                    );
                                    electro_raw +=
                                        (l_charge[ligand_index] * r_charge[ri])
                                            / (dielectric * distance.max(0.5));
                                    if l_hyd[ligand_index] != 0
                                        && r_hyd[ri] != 0
                                        && distance <= 1.25 * sigma
                                    {
                                        hydrophobic_count += 1;
                                        hydrophobic_raw +=
                                            (1.0 - distance / (1.25 * sigma)).max(0.0);
                                    }
                                    if l_polar[ligand_index] != 0
                                        && distance <= polar_burial_distance
                                    {
                                        buried[ligand_index] = true;
                                    }
                                    let donor = l_donor[ligand_index];
                                    if donor >= 0 && r_acc[ri] != 0 {
                                        let reward = hbond_reward(
                                            pose[donor as usize],
                                            pose[ligand_index],
                                            receptor[ri],
                                            hbond_distance_max,
                                        );
                                        if reward > 0.0 {
                                            hbond_raw += reward;
                                            hbond_count += 1;
                                            satisfied[donor as usize] = true;
                                        }
                                    }
                                    let rdonor = r_donor[ri];
                                    if rdonor >= 0 && l_acc[ligand_index] != 0 {
                                        let reward = hbond_reward(
                                            receptor[rdonor as usize],
                                            receptor[ri],
                                            pose[ligand_index],
                                            hbond_distance_max,
                                        );
                                        if reward > 0.0 {
                                            hbond_raw += reward;
                                            hbond_count += 1;
                                            satisfied[ligand_index] = true;
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                let buried_count = buried.iter().filter(|value| **value).count() as i64;
                let desolvation_raw = buried
                    .iter()
                    .zip(satisfied.iter())
                    .filter(|(buried_flag, satisfied_flag)| **buried_flag && !**satisfied_flag)
                    .count() as i64;
                Ok((
                    typed_vdw_raw,
                    electro_raw,
                    hydrophobic_raw,
                    hydrophobic_count,
                    candidate_count,
                    hbond_raw,
                    hbond_count,
                    buried_count,
                    desolvation_raw,
                ))
            })
            .collect();
    let mut typed = Vec::with_capacity(results.len());
    let mut electro = Vec::with_capacity(results.len());
    let mut hydrophobic = Vec::with_capacity(results.len());
    let mut hydrophobic_count = Vec::with_capacity(results.len());
    let mut candidate_count = Vec::with_capacity(results.len());
    let mut hbond = Vec::with_capacity(results.len());
    let mut hbond_count = Vec::with_capacity(results.len());
    let mut buried_count = Vec::with_capacity(results.len());
    let mut desolvation = Vec::with_capacity(results.len());
    for result in results {
        let values = result.map_err(|message| PyValueError::new_err(message))?;
        typed.push(values.0);
        electro.push(values.1);
        hydrophobic.push(values.2);
        hydrophobic_count.push(values.3);
        candidate_count.push(values.4);
        hbond.push(values.5);
        hbond_count.push(values.6);
        buried_count.push(values.7);
        desolvation.push(values.8);
    }
    Ok((
        PyArray1::from_vec(py, typed),
        PyArray1::from_vec(py, electro),
        PyArray1::from_vec(py, hydrophobic),
        PyArray1::from_vec(py, hydrophobic_count),
        PyArray1::from_vec(py, candidate_count),
        PyArray1::from_vec(py, hbond),
        PyArray1::from_vec(py, hbond_count),
        PyArray1::from_vec(py, buried_count),
        PyArray1::from_vec(py, desolvation),
    ))
}

#[pyfunction]
#[pyo3(signature = (
    pose_coordinates,
    ligand_radii,
    ligand_epsilons,
    excluded_pairs,
    max_pair_checks
))]
fn scoring_batch_ligand_internal_vdw<'py>(
    py: Python<'py>,
    pose_coordinates: PyReadonlyArray3<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    ligand_epsilons: PyReadonlyArray1<'py, f64>,
    excluded_pairs: PyReadonlyArray2<'py, i32>,
    max_pair_checks: i64,
) -> PyResult<(&'py PyArray1<f64>, &'py PyArray1<i64>)> {
    if max_pair_checks <= 0 {
        return Err(invalid("max_pair_checks must be positive"));
    }
    let poses = copy_batch3_f64(pose_coordinates, "pose_coordinates")?;
    let radii = copy_f64_1d(ligand_radii, "ligand_radii")?;
    let epsilons = copy_f64_1d(ligand_epsilons, "ligand_epsilons")?;
    let excluded_view = excluded_pairs.as_array();
    if excluded_view.ncols() != 2 {
        return Err(invalid("excluded_pairs must have shape [E,2]"));
    }
    let ligand_count = radii.len();
    if epsilons.len() != ligand_count {
        return Err(invalid("ligand internal vdw array length mismatch"));
    }
    if poses.iter().any(|pose| pose.len() != ligand_count) {
        return Err(invalid("pose_coordinates ligand dimension mismatch"));
    }
    let mut excluded = HashSet::new();
    for row in excluded_view.outer_iter() {
        let first = row[0];
        let second = row[1];
        if first < 0 || second < 0 || first as usize >= ligand_count || second as usize >= ligand_count {
            return Err(invalid("excluded pair index out of range"));
        }
        let (a, b) = if first < second {
            (first as usize, second as usize)
        } else {
            (second as usize, first as usize)
        };
        excluded.insert((a, b));
    }
    let results: Vec<Result<(f64, i64), String>> = poses
        .par_iter()
        .map(|pose| {
            let mut value = 0.0f64;
            let mut count = 0i64;
            for first in 0..ligand_count {
                for second in (first + 1)..ligand_count {
                    if excluded.contains(&(first, second)) {
                        continue;
                    }
                    count += 1;
                    if count > max_pair_checks {
                        return Err("ligand pair capacity exceeded".into());
                    }
                    let distance = norm3(pose[first], pose[second]);
                    let sigma = radii[first] + radii[second];
                    value += lj_energy(epsilons[first], epsilons[second], sigma, distance);
                }
            }
            Ok((value, count))
        })
        .collect();
    let mut values = Vec::with_capacity(results.len());
    let mut counts = Vec::with_capacity(results.len());
    for result in results {
        let (value, count) = result.map_err(|message| PyValueError::new_err(message))?;
        values.push(value);
        counts.push(count);
    }
    Ok((
        PyArray1::from_vec(py, values),
        PyArray1::from_vec(py, counts),
    ))
}

#[pyfunction]
#[pyo3(signature = (
    flex_coordinates_batch,
    initial_flex_coordinates,
    flex_atom_indices,
    receptor_coordinates,
    heavy_bond_pairs,
    heavy_angle_triples,
    chirality_quads
))]
fn flex_geometry_deviation_batch<'py>(
    py: Python<'py>,
    flex_coordinates_batch: PyReadonlyArray3<'py, f64>,
    initial_flex_coordinates: PyReadonlyArray2<'py, f64>,
    flex_atom_indices: PyReadonlyArray1<'py, i64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    heavy_bond_pairs: PyReadonlyArray2<'py, i64>,
    heavy_angle_triples: PyReadonlyArray2<'py, i64>,
    chirality_quads: PyReadonlyArray2<'py, i64>,
) -> PyResult<(&'py PyArray1<f64>, &'py PyArray1<f64>, &'py PyArray1<f64>)> {
    let flex_batch = copy_batch3_f64(flex_coordinates_batch, "flex_coordinates_batch")?;
    let initial_flex =
        copy_rows2_f64(initial_flex_coordinates, "initial_flex_coordinates")?;
    let flex_indices = copy_i64_1d(flex_atom_indices, "flex_atom_indices")?;
    let receptor = copy_rows2_f64(receptor_coordinates, "receptor_coordinates")?;
    let bond_view = heavy_bond_pairs.as_array();
    if bond_view.ncols() != 2 {
        return Err(invalid("heavy_bond_pairs must have shape [E,2]"));
    }
    let angle_view = heavy_angle_triples.as_array();
    if angle_view.ncols() != 3 {
        return Err(invalid("heavy_angle_triples must have shape [E,3]"));
    }
    let chirality_view = chirality_quads.as_array();
    if chirality_view.ncols() != 4 {
        return Err(invalid("chirality_quads must have shape [E,4]"));
    }
    let receptor_count = receptor.len();
    if flex_indices.len() != initial_flex.len() {
        return Err(invalid("flex_atom_indices length mismatch"));
    }
    if flex_indices
        .iter()
        .any(|value| *value < 0 || *value as usize >= receptor_count)
    {
        return Err(invalid("flex atom index out of range"));
    }
    if flex_batch.iter().any(|pose| pose.len() != initial_flex.len()) {
        return Err(invalid("flex_coordinates_batch shape mismatch"));
    }
    let mut bonds: Vec<(usize, usize)> = Vec::with_capacity(bond_view.nrows());
    for row in bond_view.outer_iter() {
        let (a, b) = (row[0], row[1]);
        if a < 0 || b < 0 || a as usize >= receptor_count || b as usize >= receptor_count {
            return Err(invalid("heavy bond index out of range"));
        }
        bonds.push((a as usize, b as usize));
    }
    let mut angles: Vec<(usize, usize, usize)> = Vec::with_capacity(angle_view.nrows());
    for row in angle_view.outer_iter() {
        let (a, b, c) = (row[0], row[1], row[2]);
        if a < 0
            || b < 0
            || c < 0
            || a as usize >= receptor_count
            || b as usize >= receptor_count
            || c as usize >= receptor_count
        {
            return Err(invalid("heavy angle index out of range"));
        }
        angles.push((a as usize, b as usize, c as usize));
    }
    let mut quads: Vec<(usize, usize, usize, usize)> =
        Vec::with_capacity(chirality_view.nrows());
    for row in chirality_view.outer_iter() {
        let (a, b, c, d) = (row[0], row[1], row[2], row[3]);
        if a < 0
            || b < 0
            || c < 0
            || d < 0
            || a as usize >= receptor_count
            || b as usize >= receptor_count
            || c as usize >= receptor_count
            || d as usize >= receptor_count
        {
            return Err(invalid("chirality quad index out of range"));
        }
        quads.push((a as usize, b as usize, c as usize, d as usize));
    }
    let mut initial_full = receptor.clone();
    for (local, global_index) in flex_indices.iter().enumerate() {
        initial_full[*global_index as usize] = initial_flex[local];
    }
    let results: Vec<(f64, f64, f64)> = flex_batch
        .par_iter()
        .map(|flex_coords| {
            let mut final_full = initial_full.clone();
            for (local, global_index) in flex_indices.iter().enumerate() {
                final_full[*global_index as usize] = flex_coords[local];
            }
            let mut max_bond = 0.0f64;
            let mut max_angle = 0.0f64;
            let mut max_chirality = 0.0f64;
            for (ia, ib) in &bonds {
                let d0 = norm3(initial_full[*ia], initial_full[*ib]);
                let d1 = norm3(final_full[*ia], final_full[*ib]);
                max_bond = max_bond.max((d1 - d0).abs());
            }
            for (ia, ib, ic) in &angles {
                let v0a = sub3(initial_full[*ia], initial_full[*ib]);
                let v0c = sub3(initial_full[*ic], initial_full[*ib]);
                let v1a = sub3(final_full[*ia], final_full[*ib]);
                let v1c = sub3(final_full[*ic], final_full[*ib]);
                let n0 = norm3(v0a, [0.0, 0.0, 0.0]) * norm3(v0c, [0.0, 0.0, 0.0]);
                let n1 = norm3(v1a, [0.0, 0.0, 0.0]) * norm3(v1c, [0.0, 0.0, 0.0]);
                if n0 <= 1.0e-12 || n1 <= 1.0e-12 {
                    continue;
                }
                let cos0 = (dot3(v0a, v0c) / n0).clamp(-1.0, 1.0);
                let cos1 = (dot3(v1a, v1c) / n1).clamp(-1.0, 1.0);
                let a0 = cos0.acos().to_degrees();
                let a1 = cos1.acos().to_degrees();
                max_angle = max_angle.max((a1 - a0).abs());
            }
            for (a, b, c, d) in &quads {
                let v0 = sub3(initial_full[*b], initial_full[*a]);
                let v1 = sub3(initial_full[*c], initial_full[*a]);
                let v2 = sub3(initial_full[*d], initial_full[*a]);
                let s0 = dot3(v0, cross3(v1, v2));
                let w0 = sub3(final_full[*b], final_full[*a]);
                let w1 = sub3(final_full[*c], final_full[*a]);
                let w2 = sub3(final_full[*d], final_full[*a]);
                let s1 = dot3(w0, cross3(w1, w2));
                max_chirality = max_chirality.max((s1 - s0).abs());
            }
            (max_bond, max_angle, max_chirality)
        })
        .collect();
    let mut bonds_out = Vec::with_capacity(results.len());
    let mut angles_out = Vec::with_capacity(results.len());
    let mut chirality_out = Vec::with_capacity(results.len());
    for (bond, angle, chirality) in results {
        bonds_out.push(bond);
        angles_out.push(angle);
        chirality_out.push(chirality);
    }
    Ok((
        PyArray1::from_vec(py, bonds_out),
        PyArray1::from_vec(py, angles_out),
        PyArray1::from_vec(py, chirality_out),
    ))
}

#[pyfunction]
#[pyo3(signature = (
    ligand_coordinates_batch,
    flex_coordinates_batch,
    fixed_receptor_coordinates,
    flex_atom_indices,
    ligand_radii,
    flex_radii,
    fixed_radii,
    clash_ratio,
    contact_cutoff,
    repulsive_scale
))]
fn flex_rotamer_batch_clash_energy<'py>(
    py: Python<'py>,
    ligand_coordinates_batch: PyReadonlyArray3<'py, f64>,
    flex_coordinates_batch: PyReadonlyArray3<'py, f64>,
    fixed_receptor_coordinates: PyReadonlyArray2<'py, f64>,
    flex_atom_indices: PyReadonlyArray1<'py, i64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    flex_radii: PyReadonlyArray1<'py, f64>,
    fixed_radii: PyReadonlyArray1<'py, f64>,
    clash_ratio: f64,
    contact_cutoff: f64,
    repulsive_scale: f64,
) -> PyResult<(
    &'py PyArray1<f64>,
    &'py PyArray1<i64>,
    &'py PyArray1<f64>,
    &'py PyArray1<i64>,
)> {
    if !clash_ratio.is_finite()
        || clash_ratio <= 0.0
        || !contact_cutoff.is_finite()
        || contact_cutoff <= 0.0
        || !repulsive_scale.is_finite()
        || repulsive_scale <= 0.0
    {
        return Err(invalid("flex rotamer batch scalar parameter is invalid"));
    }
    let ligands = copy_batch3_f64(ligand_coordinates_batch, "ligand_coordinates_batch")?;
    let flex_batch = copy_batch3_f64(flex_coordinates_batch, "flex_coordinates_batch")?;
    let fixed = copy_rows2_f64(fixed_receptor_coordinates, "fixed_receptor_coordinates")?;
    let flex_indices = copy_i64_1d(flex_atom_indices, "flex_atom_indices")?;
    let l_radii = copy_f64_1d(ligand_radii, "ligand_radii")?;
    let f_radii = copy_f64_1d(flex_radii, "flex_radii")?;
    let r_radii = copy_f64_1d(fixed_radii, "fixed_radii")?;
    if r_radii.len() != fixed.len() || f_radii.len() != flex_indices.len() {
        return Err(invalid("flex rotamer radius length mismatch"));
    }
    if flex_indices
        .iter()
        .any(|value| *value < 0)
    {
        return Err(invalid("flex atom index must be non-negative"));
    }
    if ligands.len() != flex_batch.len() {
        return Err(invalid("ligand/flex batch pose count mismatch"));
    }
    if ligands.iter().any(|pose| pose.len() != l_radii.len())
        || flex_batch.iter().any(|pose| pose.len() != f_radii.len())
    {
        return Err(invalid("flex rotamer batch atom dimension mismatch"));
    }
    let results: Vec<(f64, i64, f64, i64)> = ligands
        .par_iter()
        .zip(flex_batch.par_iter())
        .map(|(ligand, flex)| {
            let mut min_distance = f64::INFINITY;
            let mut clash_count = 0i64;
            let mut total_pairs = 0i64;
            let mut repulsive_energy = 0.0f64;
            let mut contact_count = 0i64;
            for (fi, flex_atom) in flex.iter().enumerate() {
                let flex_radius = f_radii[fi];
                for (li, ligand_atom) in ligand.iter().enumerate() {
                    let distance = norm3(*flex_atom, *ligand_atom);
                    total_pairs += 1;
                    if distance < min_distance {
                        min_distance = distance;
                    }
                    let sigma = flex_radius + l_radii[li];
                    if distance < clash_ratio * sigma {
                        clash_count += 1;
                    }
                    if distance < contact_cutoff {
                        contact_count += 1;
                        repulsive_energy +=
                            repulsive_scale * (sigma / distance.max(1.0e-8)).powf(6.0);
                    }
                }
                for (ri, fixed_atom) in fixed.iter().enumerate() {
                    let distance = norm3(*flex_atom, *fixed_atom);
                    total_pairs += 1;
                    if distance < min_distance {
                        min_distance = distance;
                    }
                    let sigma = flex_radius + r_radii[ri];
                    if distance < clash_ratio * sigma {
                        clash_count += 1;
                    }
                    if distance < contact_cutoff {
                        contact_count += 1;
                        repulsive_energy +=
                            repulsive_scale * (sigma / distance.max(1.0e-8)).powf(6.0);
                    }
                }
            }
            if total_pairs == 0 {
                min_distance = 1.0e9;
            }
            (min_distance, clash_count, repulsive_energy, contact_count)
        })
        .collect();
    let mut min_out = Vec::with_capacity(results.len());
    let mut clash_out = Vec::with_capacity(results.len());
    let mut energy_out = Vec::with_capacity(results.len());
    let mut contact_out = Vec::with_capacity(results.len());
    for (min_d, clash, energy, contact) in results {
        min_out.push(min_d);
        clash_out.push(clash);
        energy_out.push(energy);
        contact_out.push(contact);
    }
    Ok((
        PyArray1::from_vec(py, min_out),
        PyArray1::from_vec(py, clash_out),
        PyArray1::from_vec(py, energy_out),
        PyArray1::from_vec(py, contact_out),
    ))
}

#[pyfunction]
#[pyo3(signature = (terms_matrix, total_scores, counts, absolute_tolerance))]
fn scoring_batch_normalize_terms<'py>(
    py: Python<'py>,
    terms_matrix: PyReadonlyArray2<'py, f64>,
    total_scores: PyReadonlyArray1<'py, f64>,
    counts: PyReadonlyArray2<'py, i64>,
    absolute_tolerance: f64,
) -> PyResult<(&'py PyArray1<f64>, &'py PyArray1<f64>, &'py PyArray1<i64>)> {
    if !absolute_tolerance.is_finite() || absolute_tolerance < 0.0 {
        return Err(invalid("absolute_tolerance must be finite and non-negative"));
    }
    let terms_view = terms_matrix.as_array();
    let counts_view = counts.as_array();
    if terms_view.ncols() != 8 {
        return Err(invalid("terms_matrix must have shape [P,8]"));
    }
    if counts_view.ncols() != 5 {
        return Err(invalid("counts must have shape [P,5]"));
    }
    if terms_view.nrows() != total_scores.len() || terms_view.nrows() != counts_view.nrows() {
        return Err(invalid("scoring batch normalize array lengths mismatch"));
    }
    let mut core_out = Vec::with_capacity(terms_view.nrows() * 8);
    let mut total_out = Vec::with_capacity(terms_view.nrows());
    let mut counts_out = Vec::with_capacity(terms_view.nrows() * 5);
    for row in 0..terms_view.nrows() {
        let mut sum = 0.0f64;
        for column in 0..8 {
            let value = terms_view[[row, column]];
            if !value.is_finite() {
                return Err(invalid("score term is not finite"));
            }
            core_out.push(value);
            sum += value;
        }
        let total = total_scores.as_slice().map_err(|_| invalid("total_scores must be contiguous"))?[row];
        if !total.is_finite() {
            return Err(invalid("score total_score is not finite"));
        }
        if (total - sum).abs() > absolute_tolerance {
            return Err(invalid(
                "scorer total_score does not match its term decomposition",
            ));
        }
        total_out.push(total);
        for column in 0..5 {
            let value = counts_view[[row, column]];
            if value < 0 {
                return Err(invalid("score count must be non-negative"));
            }
            counts_out.push(value);
        }
    }
    Ok((
        PyArray1::from_vec(py, core_out),
        PyArray1::from_vec(py, total_out),
        PyArray1::from_vec(py, counts_out),
    ))
}

#[pyfunction]
#[pyo3(signature = (values, weights, bias))]
fn scoring_batch_weighted_sum<'py>(
    py: Python<'py>,
    values: PyReadonlyArray2<'py, f64>,
    weights: PyReadonlyArray1<'py, f64>,
    bias: f64,
) -> PyResult<&'py PyArray1<f64>> {
    if !bias.is_finite() {
        return Err(invalid("bias must be finite"));
    }
    let value_view = values.as_array();
    let weight_values = copy_f64_1d(weights, "weights")?;
    if value_view.ncols() != weight_values.len() {
        return Err(invalid("weighted sum dimension mismatch"));
    }
    let mut totals = Vec::with_capacity(value_view.nrows());
    for row in value_view.outer_iter() {
        let mut total = bias;
        for column in 0..weight_values.len() {
            let value = row[column];
            if !value.is_finite() {
                return Err(invalid("weighted sum values must be finite"));
            }
            total += value * weight_values[column];
        }
        totals.push(total);
    }
    Ok(PyArray1::from_vec(py, totals))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(scoring_batch_receptor_terms, module)?)?;
    module.add_function(wrap_pyfunction!(
        scoring_batch_ligand_internal_vdw,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(flex_geometry_deviation_batch, module)?)?;
    module.add_function(wrap_pyfunction!(
        flex_rotamer_batch_clash_energy,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(scoring_batch_normalize_terms, module)?)?;
    module.add_function(wrap_pyfunction!(scoring_batch_weighted_sum, module)?)?;
    module.add(
        "SCORING_SIDECHAIN_BATCH_KERNELS_ID",
        SCORING_SIDECHAIN_BATCH_KERNELS_ID,
    )?;
    Ok(())
}
