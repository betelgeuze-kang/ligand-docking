//! Native batch kernels for the Engine V2 standalone docking pipeline hot path.
//!
//! Covers batch pose filtering, scorer-term score combination, duplicate pose
//! removal and stable eligible-candidate ranking.  All kernels are pure,
//! validate shapes/finiteness fail-closed, and allocate fresh NumPy outputs.
//! No network, filesystem or global mutable state is used.

use numpy::{PyArray1, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use std::cmp::Ordering;
use std::collections::HashMap;

pub const PIPELINE_BATCH_KERNELS_ID: &str =
    "betelgeuze.engine_v2.pipeline_batch_kernels/1.0.0";

fn invalid(message: impl Into<String>) -> PyErr {
    PyValueError::new_err(message.into())
}

fn copy_u8(array: PyReadonlyArray1<'_, u8>, name: &str) -> PyResult<Vec<u8>> {
    array
        .as_slice()
        .map(|slice| slice.to_vec())
        .map_err(|_| invalid(format!("{name} must be contiguous")))
}

fn copy_f64(array: PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec<f64>> {
    let values = array
        .as_slice()
        .map_err(|_| invalid(format!("{name} must be contiguous")))?
        .to_vec();
    if values.iter().any(|value| !value.is_finite()) {
        return Err(invalid(format!("{name} must be finite")));
    }
    Ok(values)
}

fn copy_i64(array: PyReadonlyArray1<'_, i64>, name: &str) -> PyResult<Vec<i64>> {
    let values = array
        .as_slice()
        .map_err(|_| invalid(format!("{name} must be contiguous")))?
        .to_vec();
    if values.iter().any(|value| *value < 0) {
        return Err(invalid(format!("{name} must be non-negative")));
    }
    Ok(values)
}

#[inline]
fn compare_scores(a: f64, b: f64, lower_better: bool) -> Ordering {
    let ordering = a.partial_cmp(&b).unwrap_or(Ordering::Equal);
    if lower_better {
        ordering
    } else {
        ordering.reverse()
    }
}

fn validate_rank_inputs(
    scores: &[f64],
    proposal_indices: &[i64],
    candidate_ids: &[String],
) -> PyResult<()> {
    if scores.len() != proposal_indices.len() || scores.len() != candidate_ids.len() {
        return Err(invalid("pipeline rank array lengths mismatch"));
    }
    Ok(())
}

#[pyfunction]
#[pyo3(signature = (success_flags, eligible_flags))]
fn pipeline_batch_filter_eligible<'py>(
    py: Python<'py>,
    success_flags: PyReadonlyArray1<'py, u8>,
    eligible_flags: PyReadonlyArray1<'py, u8>,
) -> PyResult<&'py PyArray1<i64>> {
    let success = copy_u8(success_flags, "success_flags")?;
    let eligible = copy_u8(eligible_flags, "eligible_flags")?;
    if success.len() != eligible.len() {
        return Err(invalid("pipeline filter array lengths mismatch"));
    }
    let selected: Vec<i64> = success
        .iter()
        .zip(eligible.iter())
        .enumerate()
        .filter_map(|(index, (is_success, is_eligible))| {
            if *is_success != 0 && *is_eligible != 0 {
                Some(index as i64)
            } else {
                None
            }
        })
        .collect();
    Ok(PyArray1::from_vec(py, selected))
}

#[pyfunction]
#[pyo3(signature = (terms))]
fn pipeline_batch_combine_score_terms<'py>(
    py: Python<'py>,
    terms: PyReadonlyArray2<'py, f64>,
) -> PyResult<&'py PyArray1<f64>> {
    let view = terms.as_array();
    let columns = view.ncols();
    if columns == 0 {
        return Err(invalid("score term matrix must have at least one column"));
    }
    let mut totals = Vec::with_capacity(view.nrows());
    for row in view.outer_iter() {
        let mut total = 0.0f64;
        for column in 0..columns {
            let value = row[column];
            if !value.is_finite() {
                return Err(invalid("score terms must be finite"));
            }
            total += value;
        }
        totals.push(total);
    }
    Ok(PyArray1::from_vec(py, totals))
}

#[pyfunction]
#[pyo3(signature = (scores, proposal_indices, candidate_ids, lower_better, top_k))]
fn pipeline_batch_deduplicate_rank<'py>(
    py: Python<'py>,
    scores: PyReadonlyArray1<'py, f64>,
    proposal_indices: PyReadonlyArray1<'py, i64>,
    candidate_ids: Vec<String>,
    lower_better: bool,
    top_k: i64,
) -> PyResult<(&'py PyArray1<i64>, &'py PyArray1<i64>, &'py PyArray1<i64>, i64)> {
    let score_values = copy_f64(scores, "scores")?;
    let indices = copy_i64(proposal_indices, "proposal_indices")?;
    validate_rank_inputs(&score_values, &indices, &candidate_ids)?;
    let count = score_values.len();
    let key_cmp = |left: usize, right: usize| -> Ordering {
        compare_scores(score_values[left], score_values[right], lower_better)
            .then(indices[left].cmp(&indices[right]))
            .then(candidate_ids[left].cmp(&candidate_ids[right]))
            .then(left.cmp(&right))
    };
    let mut winners: HashMap<&str, usize> = HashMap::with_capacity(count);
    let mut duplicate_indices: Vec<usize> = Vec::new();
    for index in 0..count {
        let identifier = candidate_ids[index].as_str();
        match winners.get(identifier).copied() {
            None => {
                winners.insert(identifier, index);
            }
            Some(existing) => {
                if key_cmp(index, existing) == Ordering::Less {
                    duplicate_indices.push(existing);
                    winners.insert(identifier, index);
                } else {
                    duplicate_indices.push(index);
                }
            }
        }
    }
    let mut unique_indices: Vec<usize> = winners.into_values().collect();
    unique_indices.sort_by(|left, right| key_cmp(*left, *right));
    duplicate_indices.sort_unstable();
    let duplicate_count = duplicate_indices.len() as i64;
    let top_limit = top_k.max(0).min(unique_indices.len() as i64) as usize;
    let top_indices: Vec<i64> = unique_indices
        .iter()
        .take(top_limit)
        .map(|value| *value as i64)
        .collect();
    let ranked: Vec<i64> = unique_indices
        .iter()
        .map(|value| *value as i64)
        .collect();
    let duplicates: Vec<i64> = duplicate_indices
        .iter()
        .map(|value| *value as i64)
        .collect();
    Ok((
        PyArray1::from_vec(py, ranked),
        PyArray1::from_vec(py, top_indices),
        PyArray1::from_vec(py, duplicates),
        duplicate_count,
    ))
}

#[pyfunction]
#[pyo3(signature = (
    success_flags,
    eligible_flags,
    scores,
    proposal_indices,
    candidate_ids,
    lower_better,
    top_k
))]
fn pipeline_batch_rank_eligible<'py>(
    py: Python<'py>,
    success_flags: PyReadonlyArray1<'py, u8>,
    eligible_flags: PyReadonlyArray1<'py, u8>,
    scores: PyReadonlyArray1<'py, f64>,
    proposal_indices: PyReadonlyArray1<'py, i64>,
    candidate_ids: Vec<String>,
    lower_better: bool,
    top_k: i64,
) -> PyResult<(&'py PyArray1<i64>, &'py PyArray1<i64>, i64)> {
    let success = copy_u8(success_flags, "success_flags")?;
    let eligible = copy_u8(eligible_flags, "eligible_flags")?;
    let score_values = copy_f64(scores, "scores")?;
    let indices = copy_i64(proposal_indices, "proposal_indices")?;
    validate_rank_inputs(&score_values, &indices, &candidate_ids)?;
    if success.len() != score_values.len() || eligible.len() != score_values.len() {
        return Err(invalid("pipeline rank array lengths mismatch"));
    }
    let mut ranked: Vec<usize> = (0..score_values.len())
        .filter(|index| success[*index] != 0 && eligible[*index] != 0)
        .collect();
    ranked.sort_by(|left, right| {
        compare_scores(score_values[*left], score_values[*right], lower_better)
            .then(indices[*left].cmp(&indices[*right]))
            .then(candidate_ids[*left].cmp(&candidate_ids[*right]))
            .then(left.cmp(right))
    });
    let eligible_count = ranked.len() as i64;
    let top_limit = top_k.max(0).min(eligible_count) as usize;
    let top_indices: Vec<i64> = ranked
        .iter()
        .take(top_limit)
        .map(|value| *value as i64)
        .collect();
    let ordered: Vec<i64> = ranked.iter().map(|value| *value as i64).collect();
    Ok((
        PyArray1::from_vec(py, ordered),
        PyArray1::from_vec(py, top_indices),
        eligible_count,
    ))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(pipeline_batch_filter_eligible, module)?)?;
    module.add_function(wrap_pyfunction!(pipeline_batch_combine_score_terms, module)?)?;
    module.add_function(wrap_pyfunction!(pipeline_batch_deduplicate_rank, module)?)?;
    module.add_function(wrap_pyfunction!(pipeline_batch_rank_eligible, module)?)?;
    module.add(
        "PIPELINE_BATCH_KERNELS_ID",
        PIPELINE_BATCH_KERNELS_ID,
    )?;
    Ok(())
}
