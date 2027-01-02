//! Native batch kernels for backmapping scoring and HTVS candidate aggregation.
//!
//! Synthetic/geometry numerics only.  All functions validate shapes and
//! finiteness fail-closed and return newly allocated NumPy outputs.  No
//! network, filesystem or global mutable state is used.

use numpy::{PyArray1, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;

pub const BACKMAPPING_BATCH_KERNELS_ID: &str =
    "betelgeuze.engine_v2.backmapping_batch_kernels/1.0.0";
const BACKMAPPING_DEFAULT_CUTOFF: f64 = 4.0;
const BACKMAPPING_CLOSE_CONTACT_CUTOFF: f32 = 4.5;
const BACKMAPPING_CLASH_CUTOFF: f32 = 2.1;
const BACKMAPPING_HBOND_CUTOFF: f32 = 3.6;

fn invalid(message: impl Into<String>) -> PyErr {
    PyValueError::new_err(message.into())
}

fn finite_rows_f32(
    array: PyReadonlyArray2<'_, f32>,
    name: &str,
) -> PyResult<Vec<[f32; 3]>> {
    let view = array.as_array();
    if view.ncols() != 3 {
        return Err(invalid(format!("{name} must have shape [N,3]")));
    }
    let mut out = Vec::with_capacity(view.nrows());
    for row in view.outer_iter() {
        let values = [row[0], row[1], row[2]];
        if values.iter().any(|value| !value.is_finite()) {
            return Err(invalid(format!("{name} must be finite")));
        }
        out.push(values);
    }
    Ok(out)
}

fn finite_frames_f32(
    array: PyReadonlyArray3<'_, f32>,
    name: &str,
) -> PyResult<Vec<Vec<[f32; 3]>>> {
    let view = array.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(invalid(format!("{name} must have shape [F,L,3]")));
    }
    let mut out = Vec::with_capacity(shape[0]);
    for frame_index in 0..shape[0] {
        let mut frame = Vec::with_capacity(shape[1]);
        for atom_index in 0..shape[1] {
            let values = [
                view[[frame_index, atom_index, 0]],
                view[[frame_index, atom_index, 1]],
                view[[frame_index, atom_index, 2]],
            ];
            if values.iter().any(|value| !value.is_finite()) {
                return Err(invalid(format!("{name} must be finite")));
            }
            frame.push(values);
        }
        out.push(frame);
    }
    Ok(out)
}

fn finite_f64(array: PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec<f64>> {
    let slice = array
        .as_slice()
        .map_err(|_| invalid(format!("{name} must be contiguous")))?;
    if slice.iter().any(|value| !value.is_finite()) {
        return Err(invalid(format!("{name} must be finite")));
    }
    Ok(slice.to_vec())
}

#[inline]
fn distance_f32(first: [f32; 3], second: [f32; 3]) -> f32 {
    let dx = first[0] - second[0];
    let dy = first[1] - second[1];
    let dz = first[2] - second[2];
    let sum = dx * dx + dy * dy + dz * dz;
    sum.sqrt()
}

struct FrameScore {
    min_distance: f64,
    contact_fraction: f64,
    contact_count: f64,
    close_contact_count: f64,
    clash_count: f64,
    delta_g: f64,
    e_vdw: f64,
    e_polar: f64,
    e_nonpolar: f64,
    e_solvation: f64,
}

fn score_frame(
    protein: &[[f32; 3]],
    frame: &[[f32; 3]],
    affinity: f64,
    polar_norm: f64,
    logp_norm: f64,
    cutoff: f32,
) -> FrameScore {
    let mut minimum = f32::INFINITY;
    let mut contacts: i64 = 0;
    let mut close_contacts: i64 = 0;
    let mut clashes: i64 = 0;
    let mut hbond_contacts: i64 = 0;
    for protein_atom in protein {
        for ligand_atom in frame {
            let distance = distance_f32(*protein_atom, *ligand_atom);
            if distance < minimum {
                minimum = distance;
            }
            if distance < cutoff {
                contacts += 1;
            }
            if distance < BACKMAPPING_CLOSE_CONTACT_CUTOFF {
                close_contacts += 1;
            }
            if distance < BACKMAPPING_CLASH_CUTOFF {
                clashes += 1;
            }
            if distance < BACKMAPPING_HBOND_CUTOFF {
                hbond_contacts += 1;
            }
        }
    }
    let min_distance = minimum as f64;
    let pair_count = (protein.len() * frame.len()) as f64;
    let denominator = pair_count.max(1.0);
    let contacts_f = contacts as f64;
    let close_f = close_contacts as f64;
    let clashes_f = clashes as f64;
    let hbond_f = hbond_contacts as f64;
    let contact_fraction = contacts_f / denominator;
    let e_vdw = -(0.015 + 0.05 * affinity) * contacts_f
        - (0.03 + 0.07 * affinity) * close_f
        + (0.22 + 0.05 * (1.0 - affinity)) * clashes_f;
    let e_polar = -(0.02 + 0.04 * polar_norm) * hbond_f;
    let e_nonpolar = -(0.01 + 0.06 * logp_norm) * contacts_f;
    let e_solvation = 0.12 * (min_distance - 4.0).max(0.0)
        + 0.35 * (0.20 - contact_fraction).max(0.0);
    let delta_g = e_vdw + e_polar + e_nonpolar + e_solvation;
    FrameScore {
        min_distance,
        contact_fraction,
        contact_count: contacts_f,
        close_contact_count: close_f,
        clash_count: clashes_f,
        delta_g,
        e_vdw,
        e_polar,
        e_nonpolar,
        e_solvation,
    }
}

#[pyfunction]
#[pyo3(signature = (
    protein_coords,
    ligand_frames,
    props,
    contact_cutoff,
    hbond_weight
))]
fn backmapping_frame_proxy_batch<'py>(
    py: Python<'py>,
    protein_coords: PyReadonlyArray2<'py, f32>,
    ligand_frames: PyReadonlyArray3<'py, f32>,
    props: PyReadonlyArray1<'py, f64>,
    contact_cutoff: f64,
    hbond_weight: f64,
) -> PyResult<(
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
)> {
    if !contact_cutoff.is_finite() || contact_cutoff <= 0.0 || !hbond_weight.is_finite() {
        return Err(invalid("backmapping batch scalar parameter is invalid"));
    }
    let protein = finite_rows_f32(protein_coords, "protein_coords")?;
    let frames = finite_frames_f32(ligand_frames, "ligand_frames")?;
    let prop_values = finite_f64(props, "props")?;
    if prop_values.len() != 4 {
        return Err(invalid("props must have length 4"));
    }
    if protein.is_empty() || frames.is_empty() || frames.iter().any(|frame| frame.is_empty()) {
        let empty = || PyArray1::from_vec(py, Vec::<f64>::new());
        return Ok((
            empty(),
            empty(),
            empty(),
            empty(),
            empty(),
            empty(),
            empty(),
            empty(),
            empty(),
            empty(),
        ));
    }
    let affinity = prop_values[0];
    let polar_norm = prop_values[1];
    let logp_norm = prop_values[2];
    let _onsps_norm = prop_values[3];
    let cutoff = contact_cutoff as f32;
    let _ = BACKMAPPING_DEFAULT_CUTOFF;
    let scores: Vec<FrameScore> = frames
        .par_iter()
        .map(|frame| {
            score_frame(
                &protein,
                frame,
                affinity,
                polar_norm,
                logp_norm,
                cutoff,
            )
        })
        .collect();
    let mut min_distances = Vec::with_capacity(scores.len());
    let mut contact_fractions = Vec::with_capacity(scores.len());
    let mut contact_counts = Vec::with_capacity(scores.len());
    let mut close_counts = Vec::with_capacity(scores.len());
    let mut clash_counts = Vec::with_capacity(scores.len());
    let mut delta_g = Vec::with_capacity(scores.len());
    let mut e_vdw = Vec::with_capacity(scores.len());
    let mut e_polar = Vec::with_capacity(scores.len());
    let mut e_nonpolar = Vec::with_capacity(scores.len());
    let mut e_solvation = Vec::with_capacity(scores.len());
    for score in scores {
        min_distances.push(score.min_distance);
        contact_fractions.push(score.contact_fraction);
        contact_counts.push(score.contact_count);
        close_counts.push(score.close_contact_count);
        clash_counts.push(score.clash_count);
        delta_g.push(score.delta_g);
        e_vdw.push(score.e_vdw);
        e_polar.push(score.e_polar);
        e_nonpolar.push(score.e_nonpolar);
        e_solvation.push(score.e_solvation);
    }
    Ok((
        PyArray1::from_vec(py, min_distances),
        PyArray1::from_vec(py, contact_fractions),
        PyArray1::from_vec(py, contact_counts),
        PyArray1::from_vec(py, close_counts),
        PyArray1::from_vec(py, clash_counts),
        PyArray1::from_vec(py, delta_g),
        PyArray1::from_vec(py, e_vdw),
        PyArray1::from_vec(py, e_polar),
        PyArray1::from_vec(py, e_nonpolar),
        PyArray1::from_vec(py, e_solvation),
    ))
}

#[pyfunction]
#[pyo3(signature = (protein_coords, ligand_coords))]
fn backmapping_closest_distance_pair(
    protein_coords: PyReadonlyArray2<'_, f32>,
    ligand_coords: PyReadonlyArray2<'_, f32>,
) -> PyResult<(f64, Vec<f32>, Vec<f32>)> {
    let protein = finite_rows_f32(protein_coords, "protein_coords")?;
    let ligand = finite_rows_f32(ligand_coords, "ligand_coords")?;
    if protein.is_empty() || ligand.is_empty() {
        return Ok((999.0, vec![0.0, 0.0, 0.0], vec![0.0, 0.0, 0.0]));
    }
    let mut minimum = f32::INFINITY;
    let mut best_protein = 0usize;
    let mut best_ligand = 0usize;
    for (protein_index, protein_atom) in protein.iter().enumerate() {
        for (ligand_index, ligand_atom) in ligand.iter().enumerate() {
            let distance = distance_f32(*protein_atom, *ligand_atom);
            if distance < minimum {
                minimum = distance;
                best_protein = protein_index;
                best_ligand = ligand_index;
            }
        }
    }
    Ok((
        minimum as f64,
        protein[best_protein].to_vec(),
        ligand[best_ligand].to_vec(),
    ))
}

#[pyfunction]
#[pyo3(signature = (scores, distances, valid_mask, lower_better, top_k))]
fn htvs_filter_rank_aggregate<'py>(
    py: Python<'py>,
    scores: PyReadonlyArray1<'py, f64>,
    distances: PyReadonlyArray1<'py, f64>,
    valid_mask: PyReadonlyArray1<'py, u8>,
    lower_better: bool,
    top_k: i64,
) -> PyResult<(
    &'py PyArray1<i64>,
    i64,
    i64,
    f64,
    f64,
    f64,
    f64,
    f64,
)> {
    let score_values = finite_f64(scores, "scores")?;
    let distance_values = finite_f64(distances, "distances")?;
    let mask_values = valid_mask
        .as_slice()
        .map_err(|_| invalid("valid_mask must be contiguous"))?;
    if score_values.len() != distance_values.len() || score_values.len() != mask_values.len() {
        return Err(invalid("htvs filter/rank array lengths mismatch"));
    }
    let mut candidates: Vec<(f64, usize)> = Vec::new();
    for (index, ((score, distance), mask)) in score_values
        .iter()
        .zip(distance_values.iter())
        .zip(mask_values.iter())
        .enumerate()
    {
        let _ = distance;
        if *mask == 0 {
            continue;
        }
        if !score.is_finite() {
            return Err(invalid("htvs scores must be finite"));
        }
        candidates.push((*score, index));
    }
    candidates.sort_by(|a, b| {
        let ordering = a
            .0
            .partial_cmp(&b.0)
            .unwrap_or(std::cmp::Ordering::Equal);
        let ordered = if lower_better {
            ordering
        } else {
            ordering.reverse()
        };
        ordered.then(a.1.cmp(&b.1))
    });
    let filtered_count = candidates.len() as i64;
    let top_count = top_k.max(0).min(filtered_count) as usize;
    let sorted_indices: Vec<i64> = candidates.iter().map(|(_, idx)| *idx as i64).collect();
    let mut top_distances: Vec<f64> = Vec::with_capacity(top_count);
    for (_, index) in candidates.iter().take(top_count) {
        top_distances.push(distance_values[*index]);
    }
    let (mean_distance, min_distance, max_distance) = if top_distances.is_empty() {
        (f64::NAN, f64::NAN, f64::NAN)
    } else {
        let sum: f64 = top_distances.iter().sum();
        let min_value = top_distances
            .iter()
            .copied()
            .fold(f64::INFINITY, f64::min);
        let max_value = top_distances
            .iter()
            .copied()
            .fold(f64::NEG_INFINITY, f64::max);
        (sum / top_distances.len() as f64, min_value, max_value)
    };
    let (score_min, score_max) = if candidates.is_empty() {
        (f64::NAN, f64::NAN)
    } else {
        let first = candidates[0].0;
        let last = candidates[candidates.len() - 1].0;
        if lower_better {
            (first, last)
        } else {
            (last, first)
        }
    };
    Ok((
        PyArray1::from_vec(py, sorted_indices),
        filtered_count,
        top_count as i64,
        mean_distance,
        min_distance,
        max_distance,
        score_min,
        score_max,
    ))
}

#[inline]
fn distance_f64_from_f32(first: [f32; 3], second: [f32; 3]) -> f64 {
    let dx = first[0] as f64 - second[0] as f64;
    let dy = first[1] as f64 - second[1] as f64;
    let dz = first[2] as f64 - second[2] as f64;
    (dx * dx + dy * dy + dz * dz).sqrt()
}

#[inline]
fn norm_f32(value: [f32; 3]) -> f32 {
    (value[0] * value[0] + value[1] * value[1] + value[2] * value[2]).sqrt()
}

#[inline]
fn add_f32(left: [f32; 3], right: [f32; 3]) -> [f32; 3] {
    [left[0] + right[0], left[1] + right[1], left[2] + right[2]]
}

#[inline]
fn sub_f32(left: [f32; 3], right: [f32; 3]) -> [f32; 3] {
    [left[0] - right[0], left[1] - right[1], left[2] - right[2]]
}

fn closest_pair_f32(
    protein: &[[f32; 3]],
    ligand: &[[f32; 3]],
) -> (f64, [f32; 3], [f32; 3]) {
    if protein.is_empty() || ligand.is_empty() {
        return (999.0, [0.0; 3], [0.0; 3]);
    }
    let mut minimum = f32::INFINITY;
    let mut best_protein = protein[0];
    let mut best_ligand = ligand[0];
    for protein_atom in protein {
        for ligand_atom in ligand {
            let distance = distance_f32(*protein_atom, *ligand_atom);
            if distance < minimum {
                minimum = distance;
                best_protein = *protein_atom;
                best_ligand = *ligand_atom;
            }
        }
    }
    (minimum as f64, best_protein, best_ligand)
}

fn mean_f32(rows: &[[f32; 3]]) -> [f32; 3] {
    if rows.is_empty() {
        return [0.0; 3];
    }
    let mut total = [0.0f64; 3];
    for row in rows {
        total[0] += row[0] as f64;
        total[1] += row[1] as f64;
        total[2] += row[2] as f64;
    }
    let count = rows.len() as f64;
    [
        (total[0] / count) as f32,
        (total[1] / count) as f32,
        (total[2] / count) as f32,
    ]
}

#[pyfunction]
#[pyo3(signature = (
    protein_frames,
    ligand_frames,
    model_frames,
    target_min_distance,
    max_translation,
    max_steps
))]
fn backmapping_clash_relief_batch<'py>(
    py: Python<'py>,
    protein_frames: PyReadonlyArray3<'py, f32>,
    ligand_frames: PyReadonlyArray3<'py, f32>,
    model_frames: PyReadonlyArray3<'py, f32>,
    target_min_distance: f64,
    max_translation: f64,
    max_steps: i64,
) -> PyResult<(
    &'py PyArray1<f32>,
    &'py PyArray1<f32>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<i64>,
    &'py PyArray1<u8>,
)> {
    if !target_min_distance.is_finite() || target_min_distance < 0.0 {
        return Err(invalid("target_min_distance must be finite and non-negative"));
    }
    if !max_translation.is_finite() || max_translation < 0.0 {
        return Err(invalid("max_translation must be finite and non-negative"));
    }
    if max_steps < 0 {
        return Err(invalid("max_steps must be non-negative"));
    }
    let proteins = finite_frames_f32(protein_frames, "protein_frames")?;
    let ligands = finite_frames_f32(ligand_frames, "ligand_frames")?;
    let models = finite_frames_f32(model_frames, "model_frames")?;
    if proteins.len() != ligands.len() || models.len() != ligands.len() {
        return Err(invalid("clash relief batch frame count mismatch"));
    }
    let results: Vec<(
        Vec<[f32; 3]>,
        Vec<[f32; 3]>,
        f64,
        f64,
        f64,
        i64,
        u8,
    )> = proteins
        .par_iter()
        .zip(ligands.par_iter())
        .zip(models.par_iter())
        .map(|((protein, base_initial), model_initial)| {
            let mut base = base_initial.clone();
            let mut model = model_initial.clone();
            let mut initial_min = 999.0f64;
            if !protein.is_empty() && !base.is_empty() && !model.is_empty() {
                initial_min = closest_pair_f32(protein, &model).0;
            }
            let mut total_shift = [0.0f32; 3];
            let mut step_count = 0i64;
            if !protein.is_empty() && !base.is_empty() && !model.is_empty() {
                for _ in 0..max_steps {
                    let (min_d, prot_atom, lig_atom) = closest_pair_f32(protein, &model);
                    if min_d >= target_min_distance || max_translation <= 0.0 {
                        break;
                    }
                    let mut direction = sub_f32(lig_atom, prot_atom);
                    let mut norm = norm_f32(direction);
                    if norm <= 1.0e-6 {
                        direction = sub_f32(mean_f32(&base), mean_f32(protein));
                        norm = norm_f32(direction);
                    }
                    if norm <= 1.0e-6 {
                        direction = [1.0, 0.0, 0.0];
                        norm = 1.0;
                    }
                    direction = [
                        direction[0] / norm,
                        direction[1] / norm,
                        direction[2] / norm,
                    ];
                    let remaining = (max_translation - norm_f32(total_shift) as f64).max(0.0);
                    if remaining <= 1.0e-6 {
                        break;
                    }
                    let step = (target_min_distance - min_d)
                        .max(0.0)
                        .min(remaining)
                        .min(0.35);
                    if step <= 1.0e-6 {
                        break;
                    }
                    let step_f32 = step as f32;
                    let shift = [
                        direction[0] * step_f32,
                        direction[1] * step_f32,
                        direction[2] * step_f32,
                    ];
                    for atom in base.iter_mut() {
                        *atom = add_f32(*atom, shift);
                    }
                    for atom in model.iter_mut() {
                        *atom = add_f32(*atom, shift);
                    }
                    total_shift = add_f32(total_shift, shift);
                    step_count += 1;
                }
            }
            let repaired_min = if !protein.is_empty() && !base.is_empty() && !model.is_empty() {
                closest_pair_f32(protein, &model).0
            } else {
                999.0
            };
            (
                base,
                model,
                initial_min,
                repaired_min,
                norm_f32(total_shift) as f64,
                step_count,
                if step_count > 0 { 1 } else { 0 },
            )
        })
        .collect();
    let mut base_flat: Vec<f32> = Vec::new();
    let mut model_flat: Vec<f32> = Vec::new();
    let mut initial_out = Vec::with_capacity(results.len());
    let mut repaired_out = Vec::with_capacity(results.len());
    let mut translation_out = Vec::with_capacity(results.len());
    let mut step_out = Vec::with_capacity(results.len());
    let mut applied_out = Vec::with_capacity(results.len());
    for (base, model, initial_min, repaired_min, translation, steps, applied) in results {
        for atom in base {
            base_flat.extend_from_slice(&atom);
        }
        for atom in model {
            model_flat.extend_from_slice(&atom);
        }
        initial_out.push(initial_min);
        repaired_out.push(repaired_min);
        translation_out.push(translation);
        step_out.push(steps);
        applied_out.push(applied);
    }
    Ok((
        PyArray1::from_vec(py, base_flat),
        PyArray1::from_vec(py, model_flat),
        PyArray1::from_vec(py, initial_out),
        PyArray1::from_vec(py, repaired_out),
        PyArray1::from_vec(py, translation_out),
        PyArray1::from_vec(py, step_out),
        PyArray1::from_vec(py, applied_out),
    ))
}

#[pyfunction]
#[pyo3(signature = (
    protein_frames,
    ligand_frames,
    props,
    contact_cutoff,
    hbond_weight,
    model_code,
    site_count_mean
))]
fn backmapping_frame_proxy_batch_general<'py>(
    py: Python<'py>,
    protein_frames: PyReadonlyArray3<'py, f32>,
    ligand_frames: PyReadonlyArray3<'py, f32>,
    props: PyReadonlyArray1<'py, f64>,
    contact_cutoff: f64,
    hbond_weight: f64,
    model_code: i64,
    site_count_mean: f64,
) -> PyResult<(
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
)> {
    if !contact_cutoff.is_finite() || contact_cutoff <= 0.0 || !hbond_weight.is_finite() {
        return Err(invalid("backmapping general batch scalar parameter is invalid"));
    }
    if !site_count_mean.is_finite() {
        return Err(invalid("site_count_mean must be finite"));
    }
    if !(0..=2).contains(&model_code) {
        return Err(invalid("model_code must be 0, 1 or 2"));
    }
    let proteins = finite_frames_f32(protein_frames, "protein_frames")?;
    let ligands = finite_frames_f32(ligand_frames, "ligand_frames")?;
    if proteins.len() != ligands.len() {
        return Err(invalid("protein and ligand frame count mismatch"));
    }
    let prop_values = finite_f64(props, "props")?;
    if prop_values.len() != 4 {
        return Err(invalid("props must have length 4"));
    }
    let affinity = prop_values[0];
    let polar_n = prop_values[1];
    let logp_n = prop_values[2];
    let onsps_n = prop_values[3];
    let mut min_distances = Vec::new();
    let mut contact_fractions = Vec::new();
    let mut contacts_out = Vec::new();
    let mut close_out = Vec::new();
    let mut clash_out = Vec::new();
    let mut delta_g_out = Vec::new();
    let mut e_vdw_out = Vec::new();
    let mut e_polar_out = Vec::new();
    let mut e_nonpolar_out = Vec::new();
    let mut e_solv_out = Vec::new();
    if proteins.is_empty()
        || ligands.is_empty()
        || proteins.iter().all(|frame| frame.is_empty())
        || ligands.iter().all(|frame| frame.is_empty())
    {
        return Ok((
            PyArray1::from_vec(py, min_distances),
            PyArray1::from_vec(py, contact_fractions),
            PyArray1::from_vec(py, contacts_out),
            PyArray1::from_vec(py, close_out),
            PyArray1::from_vec(py, clash_out),
            PyArray1::from_vec(py, delta_g_out),
            PyArray1::from_vec(py, e_vdw_out),
            PyArray1::from_vec(py, e_polar_out),
            PyArray1::from_vec(py, e_nonpolar_out),
            PyArray1::from_vec(py, e_solv_out),
        ));
    }
    let rows: Vec<(f64, f64, f64, f64, f64, f64, f64, f64, f64, f64)> = proteins
        .par_iter()
        .zip(ligands.par_iter())
        .map(|(protein, ligand)| {
            let mut minimum = f64::INFINITY;
            let mut contacts = 0.0f64;
            let mut close_contacts = 0.0f64;
            let mut clashes = 0.0f64;
            let mut hb_contacts = 0.0f64;
            for protein_atom in protein {
                for ligand_atom in ligand {
                    let distance = distance_f64_from_f32(*protein_atom, *ligand_atom);
                    if distance < minimum {
                        minimum = distance;
                    }
                    if distance < contact_cutoff {
                        contacts += 1.0;
                    }
                    if distance < 4.5 {
                        close_contacts += 1.0;
                    }
                    if distance < 2.1 {
                        clashes += 1.0;
                    }
                    if model_code == 0 {
                        if distance < 3.6 {
                            hb_contacts += 1.0;
                        }
                    } else if model_code == 1 {
                        let z = (distance - 2.9) / 0.45;
                        hb_contacts += (-(z * z)).exp();
                    }
                }
            }
            if model_code == 2 {
                for bead in ligand {
                    let bead64 = [bead[0] as f64, bead[1] as f64, bead[2] as f64];
                    let bead_norm = (bead64[0] * bead64[0]
                        + bead64[1] * bead64[1]
                        + bead64[2] * bead64[2])
                        .sqrt();
                    if bead_norm <= 1.0e-8 {
                        continue;
                    }
                    for protein_atom in protein {
                        let protein64 = [
                            protein_atom[0] as f64,
                            protein_atom[1] as f64,
                            protein_atom[2] as f64,
                        ];
                        let dx = protein64[0] - bead64[0];
                        let dy = protein64[1] - bead64[1];
                        let dz = protein64[2] - bead64[2];
                        let distance = (dx * dx + dy * dy + dz * dz).sqrt();
                        let z = (distance - 2.8) / 0.40;
                        hb_contacts += (-(z * z)).exp();
                    }
                }
            }
            let min_distance = if minimum.is_finite() { minimum } else { 999.0 };
            let denominator = (protein.len() * ligand.len()).max(1) as f64;
            let contact_fraction = contacts / denominator;
            let e_vdw = -(0.015 + 0.05 * affinity) * contacts
                - (0.03 + 0.07 * affinity) * close_contacts
                + (0.22 + 0.05 * (1.0 - affinity)) * clashes;
            let e_polar = if model_code == 2 {
                let element_weight = 1.0 + 0.08 * site_count_mean;
                -(0.03
                    + 0.06 * polar_n
                    + hbond_weight * 0.06 * onsps_n * element_weight)
                    * hb_contacts
            } else if model_code == 1 {
                -(0.02 + 0.05 * polar_n + hbond_weight * 0.05 * onsps_n) * hb_contacts
            } else {
                -(0.02 + 0.04 * polar_n) * hb_contacts
            };
            let e_nonpolar = -(0.01 + 0.06 * logp_n) * contacts;
            let mut e_solv = 0.12 * (min_distance - 4.0).max(0.0)
                + 0.35 * (0.20 - contact_fraction).max(0.0);
            if model_code == 1 || model_code == 2 {
                let unsat = ((0.25 + 0.35 * polar_n) - contact_fraction).max(0.0);
                e_solv += 0.25 * (1.0 + hbond_weight * onsps_n) * unsat;
            }
            let delta_g = e_vdw + e_polar + e_nonpolar + e_solv;
            (
                min_distance,
                contact_fraction,
                contacts,
                close_contacts,
                clashes,
                delta_g,
                e_vdw,
                e_polar,
                e_nonpolar,
                e_solv,
            )
        })
        .collect();
    for row in rows {
        min_distances.push(row.0);
        contact_fractions.push(row.1);
        contacts_out.push(row.2);
        close_out.push(row.3);
        clash_out.push(row.4);
        delta_g_out.push(row.5);
        e_vdw_out.push(row.6);
        e_polar_out.push(row.7);
        e_nonpolar_out.push(row.8);
        e_solv_out.push(row.9);
    }
    Ok((
        PyArray1::from_vec(py, min_distances),
        PyArray1::from_vec(py, contact_fractions),
        PyArray1::from_vec(py, contacts_out),
        PyArray1::from_vec(py, close_out),
        PyArray1::from_vec(py, clash_out),
        PyArray1::from_vec(py, delta_g_out),
        PyArray1::from_vec(py, e_vdw_out),
        PyArray1::from_vec(py, e_polar_out),
        PyArray1::from_vec(py, e_nonpolar_out),
        PyArray1::from_vec(py, e_solv_out),
    ))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(backmapping_frame_proxy_batch, module)?)?;
    module.add_function(wrap_pyfunction!(backmapping_closest_distance_pair, module)?)?;
    module.add_function(wrap_pyfunction!(htvs_filter_rank_aggregate, module)?)?;
    module.add_function(wrap_pyfunction!(backmapping_clash_relief_batch, module)?)?;
    module.add_function(wrap_pyfunction!(backmapping_frame_proxy_batch_general, module)?)?;
    module.add(
        "BACKMAPPING_BATCH_KERNELS_ID",
        BACKMAPPING_BATCH_KERNELS_ID,
    )?;
    Ok(())
}
