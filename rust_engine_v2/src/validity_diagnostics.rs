//! Rust kernels for P0 pose-validity diagnostics hot paths.
//!
//! Python reference remains authoritative; these kernels mirror the exact
//! distance/clash/reporting operations of
//! ``betelgeuze_engine_v2.docking.p0_validity.diagnostics`` so the caller can
//! use the native path or fall back losslessly to Python.

use numpy::{PyArray1, PyReadonlyArray3, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use rayon::prelude::*;
use std::cmp::Ordering;
use std::collections::{BTreeMap, HashMap, HashSet};

pub const P0_VALIDITY_RUST_KERNEL_ID: &str =
    "betelgeuze.engine_v2_native.p0_validity.rust/1.0.0";

fn coords3(array: PyReadonlyArray2<'_, f64>, name: &str) -> PyResult<Vec<[f64; 3]>> {
    let view = array.as_array();
    if view.shape().len() != 2 || view.shape()[1] != 3 {
        return Err(PyValueError::new_err(format!("{name} must have shape [N,3]")));
    }
    let mut out = Vec::with_capacity(view.shape()[0]);
    for row in view.outer_iter() {
        out.push([row[0], row[1], row[2]]);
    }
    Ok(out)
}

fn slice_f64(array: &PyReadonlyArray1<'_, f64>) -> Vec<f64> {
    array.as_array().iter().copied().collect()
}

fn slice_i64(array: &PyReadonlyArray1<'_, i64>) -> Vec<i64> {
    array.as_array().iter().copied().collect()
}

fn dist_linalg_norm(a: [f64; 3], b: [f64; 3]) -> f64 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    (((dx * dx) + (dy * dy)) + (dz * dz)).sqrt()
}

fn dist_einsum(a: [f64; 3], b: [f64; 3]) -> f64 {
    // NumPy einsum contraction for 3 components sums x and z before y on the
    // frozen environment; keep this order for bit-level parity.
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    (((dx * dx) + (dz * dz)) + (dy * dy)).sqrt()
}

#[derive(Clone, Copy, Debug)]
struct PairRecord {
    first_pos: usize,
    second_pos: usize,
    distance: f64,
    ratio: f64,
    overlap: f64,
    severity: f64,
    first_original: i64,
    second_original: i64,
}

fn pair_key_cmp(a: &PairRecord, b: &PairRecord) -> Ordering {
    b.severity
        .partial_cmp(&a.severity)
        .unwrap_or(Ordering::Equal)
        .then_with(|| a.first_original.cmp(&b.first_original))
        .then_with(|| a.second_original.cmp(&b.second_original))
}

struct Accumulator {
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: usize,
    first_original: Vec<i64>,
    second_original: Vec<i64>,
    evaluated_pair_count: usize,
    clash_pair_count: usize,
    contact_count: usize,
    min_distance: f64,
    min_gap: f64,
    min_ratio: f64,
    max_overlap: f64,
    max_clash_severity: f64,
    role_counts: BTreeMap<i64, usize>,
    reported: Vec<PairRecord>,
}

impl Accumulator {
    fn new(
        severe_scale: f64,
        contact_cutoff: f64,
        max_reported: usize,
        first_original: Vec<i64>,
        second_original: Vec<i64>,
    ) -> Self {
        Self {
            severe_scale,
            contact_cutoff,
            max_reported,
            first_original,
            second_original,
            evaluated_pair_count: 0,
            clash_pair_count: 0,
            contact_count: 0,
            min_distance: f64::INFINITY,
            min_gap: f64::INFINITY,
            min_ratio: f64::INFINITY,
            max_overlap: 0.0,
            max_clash_severity: 0.0,
            role_counts: BTreeMap::new(),
            reported: Vec::new(),
        }
    }

    fn add_batch<I>(&mut self, iter: I)
    where
        I: IntoIterator<Item = (f64, f64, usize, usize, i64)>,
    {
        let mut severe_entries: Vec<PairRecord> = Vec::new();
        for (distance, radius_sum, first_pos, second_pos, role_code) in iter {
            let ratio = distance / radius_sum;
            let gap = distance - radius_sum;
            let raw_overlap = radius_sum - distance;
            let overlap = if raw_overlap > 0.0 { raw_overlap } else { 0.0 };
            self.evaluated_pair_count += 1;
            if distance <= self.contact_cutoff {
                self.contact_count += 1;
            }
            if distance < self.min_distance {
                self.min_distance = distance;
            }
            if gap < self.min_gap {
                self.min_gap = gap;
            }
            if ratio < self.min_ratio {
                self.min_ratio = ratio;
            }
            if overlap > self.max_overlap {
                self.max_overlap = overlap;
            }
            if ratio < self.severe_scale {
                self.clash_pair_count += 1;
                let severity_raw = 1.0 - ratio;
                let severity = if severity_raw > 0.0 {
                    severity_raw
                } else {
                    0.0
                };
                if severity > self.max_clash_severity {
                    self.max_clash_severity = severity;
                }
                *self.role_counts.entry(role_code).or_insert(0) += 1;
                if self.max_reported > 0 {
                    let first_original = self
                        .first_original
                        .get(first_pos)
                        .copied()
                        .unwrap_or_default();
                    let second_original = self
                        .second_original
                        .get(second_pos)
                        .copied()
                        .unwrap_or_default();
                    severe_entries.push(PairRecord {
                        first_pos,
                        second_pos,
                        distance,
                        ratio,
                        overlap,
                        severity,
                        first_original,
                        second_original,
                    });
                }
            }
        }
        if self.max_reported > 0 && !severe_entries.is_empty() {
            if severe_entries.len() > self.max_reported {
                severe_entries.sort_by(|a, b| {
                    b.severity
                        .partial_cmp(&a.severity)
                        .unwrap_or(Ordering::Equal)
                });
                severe_entries.truncate(self.max_reported);
            }
            self.reported.extend(severe_entries);
            if self.reported.len() > self.max_reported {
                self.reported.sort_by(pair_key_cmp);
                self.reported.truncate(self.max_reported);
            }
        }
    }

    fn finalize(&mut self) {
        self.reported.sort_by(pair_key_cmp);
    }

    fn metrics(&self) -> (bool, Option<f64>, Option<f64>, Option<f64>) {
        let has_pairs = self.evaluated_pair_count > 0;
        (
            has_pairs,
            if has_pairs { Some(self.min_distance) } else { None },
            if has_pairs { Some(self.min_gap) } else { None },
            if has_pairs { Some(self.min_ratio) } else { None },
        )
    }
}

fn write_acc_dict<'py>(
    py: Python<'py>,
    acc: &Accumulator,
    extra: Option<(&str, PyObject)>,
    cap_exceeded: Option<usize>,
) -> PyResult<&'py PyDict> {
    let d = PyDict::new(py);
    let (_, min_distance, min_gap, min_ratio) = acc.metrics();
    d.set_item("evaluated_pair_count", acc.evaluated_pair_count)?;
    d.set_item("clash_pair_count", acc.clash_pair_count)?;
    d.set_item("contact_count", acc.contact_count)?;
    d.set_item("min_distance_angstrom", min_distance)?;
    d.set_item("min_surface_gap_angstrom", min_gap)?;
    d.set_item("min_vdw_distance_ratio", min_ratio)?;
    d.set_item("max_overlap_angstrom", acc.max_overlap)?;
    d.set_item("max_clash_severity", acc.max_clash_severity)?;
    let role_counts: Vec<(i64, usize)> = acc
        .role_counts
        .iter()
        .map(|(code, count)| (*code, *count))
        .collect();
    d.set_item("role_counts", role_counts)?;
    let reported: Vec<(usize, usize, f64, f64, f64)> = acc
        .reported
        .iter()
        .map(|p| {
            (
                p.first_pos,
                p.second_pos,
                p.distance,
                p.ratio,
                p.overlap,
            )
        })
        .collect();
    d.set_item("reported_pairs", reported)?;
    if let Some((key, value)) = extra {
        d.set_item(key, value)?;
    }
    d.set_item("cap_exceeded", cap_exceeded)?;
    Ok(d)
}

fn cap_dict<'py>(py: Python<'py>, observed: usize) -> PyResult<&'py PyDict> {
    let d = PyDict::new(py);
    d.set_item("cap_exceeded", Some(observed))?;
    Ok(d)
}

fn internal_pairs(
    coords: &[[f64; 3]],
    excluded: &[u8],
    cell_size: f64,
    reach_i64: i64,
    use_cells: bool,
) -> Vec<(usize, usize)> {
    let n = coords.len();
    let mut pairs = Vec::new();
    if n < 2 {
        return pairs;
    }
    let reach = reach_i64.max(0) as i64;
    let keys: Vec<[i64; 3]> = if use_cells {
        coords
            .iter()
            .map(|p| {
                [
                    (p[0] / cell_size).floor() as i64,
                    (p[1] / cell_size).floor() as i64,
                    (p[2] / cell_size).floor() as i64,
                ]
            })
            .collect()
    } else {
        Vec::new()
    };
    for i in 0..n {
        for j in (i + 1)..n {
            if excluded[i * n + j] != 0 {
                continue;
            }
            if use_cells {
                let dx = (keys[i][0] - keys[j][0]).abs();
                let dy = (keys[i][1] - keys[j][1]).abs();
                let dz = (keys[i][2] - keys[j][2]).abs();
                if dx > reach || dy > reach || dz > reach {
                    continue;
                }
            }
            pairs.push((i, j));
        }
    }
    pairs
}

fn internal_metric(
    i: usize,
    j: usize,
    coords: &[[f64; 3]],
    radii: &[f64],
    role_ids: &[i64],
    role_count: i64,
) -> (f64, f64, usize, usize, i64) {
    let distance = dist_linalg_norm(coords[i], coords[j]);
    let radius_sum = radii[i] + radii[j];
    let a = role_ids[i];
    let b = role_ids[j];
    let lower = a.min(b);
    let upper = a.max(b);
    (distance, radius_sum, i, j, lower * role_count + upper)
}

#[pyfunction]
fn p0_validity_internal_sparse<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    ligand_role_ids: PyReadonlyArray1<'py, i64>,
    ligand_role_count: i64,
    excluded_matrix: PyReadonlyArray2<'py, u8>,
    cell_size: f64,
    neighbor_reach: i64,
    max_pair_checks: i64,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: i64,
    original_indices: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyDict> {
    let coords = coords3(ligand_coordinates, "ligand_coordinates")?;
    let radii = slice_f64(&ligand_radii);
    let role_ids = slice_i64(&ligand_role_ids);
    let orig = slice_i64(&original_indices);
    let n = coords.len();
    if radii.len() != n || role_ids.len() != n || orig.len() != n {
        return Err(PyValueError::new_err("internal_sparse length mismatch"));
    }
    let ex_view = excluded_matrix.as_array();
    if ex_view.shape() != [n, n] {
        return Err(PyValueError::new_err("excluded_matrix shape mismatch"));
    }
    let mut excluded = Vec::with_capacity(n * n);
    for v in ex_view.iter() {
        excluded.push(*v);
    }
    let pairs = internal_pairs(&coords, &excluded, cell_size, neighbor_reach, true);
    if pairs.len() as i64 > max_pair_checks {
        return cap_dict(py, pairs.len());
    }
    let mut acc = Accumulator::new(
        severe_scale,
        contact_cutoff,
        max_reported.max(0) as usize,
        orig.clone(),
        orig,
    );
    for chunk in pairs.chunks(131_072) {
        acc.add_batch(chunk.iter().map(|&(i, j)| {
            internal_metric(i, j, &coords, &radii, &role_ids, ligand_role_count)
        }));
    }
    acc.finalize();
    write_acc_dict(py, &acc, None, None)
}

#[pyfunction]
fn p0_validity_internal_bruteforce<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    ligand_role_ids: PyReadonlyArray1<'py, i64>,
    ligand_role_count: i64,
    excluded_matrix: PyReadonlyArray2<'py, u8>,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: i64,
    original_indices: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyDict> {
    let coords = coords3(ligand_coordinates, "ligand_coordinates")?;
    let radii = slice_f64(&ligand_radii);
    let role_ids = slice_i64(&ligand_role_ids);
    let orig = slice_i64(&original_indices);
    let n = coords.len();
    if radii.len() != n || role_ids.len() != n || orig.len() != n {
        return Err(PyValueError::new_err("internal_bruteforce length mismatch"));
    }
    let ex_view = excluded_matrix.as_array();
    if ex_view.shape() != [n, n] {
        return Err(PyValueError::new_err("excluded_matrix shape mismatch"));
    }
    let mut excluded = Vec::with_capacity(n * n);
    for v in ex_view.iter() {
        excluded.push(*v);
    }
    let pairs = internal_pairs(&coords, &excluded, 1.0, 0, false);
    let mut acc = Accumulator::new(
        severe_scale,
        contact_cutoff,
        max_reported.max(0) as usize,
        orig.clone(),
        orig,
    );
    for chunk in pairs.chunks(131_072) {
        acc.add_batch(chunk.iter().map(|&(i, j)| {
            internal_metric(i, j, &coords, &radii, &role_ids, ligand_role_count)
        }));
    }
    acc.finalize();
    write_acc_dict(py, &acc, None, None)
}

fn cell_key(p: [f64; 3], cell_size: f64) -> (i64, i64, i64) {
    (
        (p[0] / cell_size).floor() as i64,
        (p[1] / cell_size).floor() as i64,
        (p[2] / cell_size).floor() as i64,
    )
}

fn cross_metric(
    ligand_pos: usize,
    receptor_pos: usize,
    lig_coords: &[[f64; 3]],
    lig_radii: &[f64],
    lig_roles: &[i64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    rec_roles: &[i64],
    receptor_role_count: i64,
) -> (f64, f64, usize, usize, i64) {
    let distance = dist_linalg_norm(rec_coords[receptor_pos], lig_coords[ligand_pos]);
    let radius_sum = lig_radii[ligand_pos] + rec_radii[receptor_pos];
    let code = lig_roles[ligand_pos] * receptor_role_count + rec_roles[receptor_pos];
    (distance, radius_sum, ligand_pos, receptor_pos, code)
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn p0_validity_cross_sparse<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    ligand_role_ids: PyReadonlyArray1<'py, i64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    receptor_role_ids: PyReadonlyArray1<'py, i64>,
    receptor_role_count: i64,
    ligand_original_indices: PyReadonlyArray1<'py, i64>,
    receptor_original_indices: PyReadonlyArray1<'py, i64>,
    cell_size: f64,
    neighbor_reach: i64,
    max_candidate_pairs: i64,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: i64,
) -> PyResult<&'py PyDict> {
    let lig_coords = coords3(ligand_coordinates, "ligand_coordinates")?;
    let lig_radii = slice_f64(&ligand_radii);
    let lig_roles = slice_i64(&ligand_role_ids);
    let lig_orig = slice_i64(&ligand_original_indices);
    let rec_coords = coords3(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = slice_f64(&receptor_radii);
    let rec_roles = slice_i64(&receptor_role_ids);
    let rec_orig = slice_i64(&receptor_original_indices);
    if lig_radii.len() != lig_coords.len()
        || lig_roles.len() != lig_coords.len()
        || lig_orig.len() != lig_coords.len()
        || rec_radii.len() != rec_coords.len()
        || rec_roles.len() != rec_coords.len()
        || rec_orig.len() != rec_coords.len()
    {
        return Err(PyValueError::new_err("cross_sparse length mismatch"));
    }
    let mut cells: HashMap<(i64, i64, i64), Vec<usize>> = HashMap::new();
    for (pos, coord) in rec_coords.iter().enumerate() {
        cells.entry(cell_key(*coord, cell_size)).or_default().push(pos);
    }
    let occupied_cells = cells.len();
    let reach = neighbor_reach.max(0) as i64;
    let mut offsets: Vec<(i64, i64, i64)> = Vec::new();
    for dx in -reach..=reach {
        for dy in -reach..=reach {
            for dz in -reach..=reach {
                offsets.push((dx, dy, dz));
            }
        }
    }
    let mut neighbor_map: HashMap<(i64, i64, i64), Vec<usize>> = HashMap::new();
    let mut candidates: Vec<(usize, usize)> = Vec::new();
    let mut total_candidates: usize = 0;
    for (lig_pos, coord) in lig_coords.iter().enumerate() {
        let key = cell_key(*coord, cell_size);
        let local = neighbor_map.entry(key).or_insert_with(|| {
            let mut local: Vec<usize> = Vec::new();
            for &(dx, dy, dz) in &offsets {
                if let Some(bucket) = cells.get(&(key.0 + dx, key.1 + dy, key.2 + dz)) {
                    if !bucket.is_empty() {
                        local.extend_from_slice(bucket);
                    }
                }
            }
            local
        });
        if local.is_empty() {
            continue;
        }
        total_candidates += local.len();
        if total_candidates as i64 > max_candidate_pairs {
            let d = cap_dict(py, total_candidates)?;
            d.set_item("occupied_receptor_cell_count", occupied_cells)?;
            return Ok(d);
        }
        for &rec_pos in local.iter() {
            candidates.push((lig_pos, rec_pos));
        }
    }
    let mut acc = Accumulator::new(
        severe_scale,
        contact_cutoff,
        max_reported.max(0) as usize,
        lig_orig,
        rec_orig,
    );
    acc.add_batch(candidates.iter().map(|&(i, j)| {
        cross_metric(
            i,
            j,
            &lig_coords,
            &lig_radii,
            &lig_roles,
            &rec_coords,
            &rec_radii,
            &rec_roles,
            receptor_role_count,
        )
    }));
    acc.finalize();
    write_acc_dict(
        py,
        &acc,
        Some(("occupied_receptor_cell_count", occupied_cells.into_py(py))),
        None,
    )
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn p0_validity_cross_bruteforce<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    ligand_role_ids: PyReadonlyArray1<'py, i64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    receptor_role_ids: PyReadonlyArray1<'py, i64>,
    receptor_role_count: i64,
    ligand_original_indices: PyReadonlyArray1<'py, i64>,
    receptor_original_indices: PyReadonlyArray1<'py, i64>,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: i64,
) -> PyResult<&'py PyDict> {
    let lig_coords = coords3(ligand_coordinates, "ligand_coordinates")?;
    let lig_radii = slice_f64(&ligand_radii);
    let lig_roles = slice_i64(&ligand_role_ids);
    let lig_orig = slice_i64(&ligand_original_indices);
    let rec_coords = coords3(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = slice_f64(&receptor_radii);
    let rec_roles = slice_i64(&receptor_role_ids);
    let rec_orig = slice_i64(&receptor_original_indices);
    if lig_radii.len() != lig_coords.len()
        || lig_roles.len() != lig_coords.len()
        || lig_orig.len() != lig_coords.len()
        || rec_radii.len() != rec_coords.len()
        || rec_roles.len() != rec_coords.len()
        || rec_orig.len() != rec_coords.len()
    {
        return Err(PyValueError::new_err("cross_bruteforce length mismatch"));
    }
    let mut acc = Accumulator::new(
        severe_scale,
        contact_cutoff,
        max_reported.max(0) as usize,
        lig_orig,
        rec_orig,
    );
    for lig_pos in 0..lig_coords.len() {
        acc.add_batch((0..rec_coords.len()).map(|rec_pos| {
            cross_metric(
                lig_pos,
                rec_pos,
                &lig_coords,
                &lig_radii,
                &lig_roles,
                &rec_coords,
                &rec_radii,
                &rec_roles,
                receptor_role_count,
            )
        }));
    }
    acc.finalize();
    write_acc_dict(py, &acc, None, None)
}

#[pyfunction]
fn p0_validity_posebusters_minimum_distance<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    clash_cutoff: f64,
) -> PyResult<&'py PyDict> {
    let lig_coords = coords3(ligand_coordinates, "ligand_coordinates")?;
    let lig_radii = slice_f64(&ligand_radii);
    let rec_coords = coords3(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = slice_f64(&receptor_radii);
    if lig_radii.len() != lig_coords.len() || rec_radii.len() != rec_coords.len() {
        return Err(PyValueError::new_err("posebusters length mismatch"));
    }
    let mut min_distance = f64::INFINITY;
    let mut min_ratio = f64::INFINITY;
    let mut clash_pair_count: usize = 0;
    for i in 0..lig_coords.len() {
        for j in 0..rec_coords.len() {
            let distance = dist_einsum(lig_coords[i], rec_coords[j]);
            let ratio = distance / (lig_radii[i] + rec_radii[j]);
            if distance < min_distance {
                min_distance = distance;
            }
            if ratio < min_ratio {
                min_ratio = ratio;
            }
            if ratio < clash_cutoff {
                clash_pair_count += 1;
            }
        }
    }
    let d = PyDict::new(py);
    d.set_item("min_distance_angstrom", min_distance)?;
    d.set_item("min_ratio", min_ratio)?;
    d.set_item("clash_pair_count", clash_pair_count)?;
    Ok(d)
}

#[pyfunction]
fn p0_validity_dg_steric_clash<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    pair_first: PyReadonlyArray1<'py, i64>,
    pair_second: PyReadonlyArray1<'py, i64>,
    lower_bounds: PyReadonlyArray1<'py, f64>,
    threshold: f64,
) -> PyResult<&'py PyDict> {
    let coords = coords3(ligand_coordinates, "ligand_coordinates")?;
    let first = slice_i64(&pair_first);
    let second = slice_i64(&pair_second);
    let bounds = slice_f64(&lower_bounds);
    if first.len() != second.len() || first.len() != bounds.len() {
        return Err(PyValueError::new_err("dg_steric_clash length mismatch"));
    }
    let mut clash_count: usize = 0;
    let mut min_bpe = f64::INFINITY;
    for k in 0..first.len() {
        let i = first[k] as usize;
        let j = second[k] as usize;
        if i >= coords.len() || j >= coords.len() {
            return Err(PyValueError::new_err("dg_steric_clash index out of range"));
        }
        let distance = dist_einsum(coords[i], coords[j]);
        let lower = bounds[k];
        let bpe = if distance >= lower {
            0.0
        } else {
            (distance - lower) / lower
        };
        if bpe < min_bpe {
            min_bpe = bpe;
        }
        if bpe < -threshold {
            clash_count += 1;
        }
    }
    let has_pairs = !first.is_empty();
    let d = PyDict::new(py);
    d.set_item("checked", true)?;
    d.set_item("passed", clash_count == 0)?;
    d.set_item("clash_pair_count", clash_count)?;
    d.set_item(
        "min_bound_percent_error",
        if has_pairs { Some(min_bpe) } else { None },
    )?;
    d.set_item("evaluated_pair_count", first.len())?;
    Ok(d)
}

#[pyfunction]
fn p0_validity_dg_topology<'py>(
    py: Python<'py>,
    bounds: PyReadonlyArray2<'py, f64>,
    atomic_numbers: PyReadonlyArray1<'py, i64>,
    bond_pairs: PyReadonlyArray2<'py, i64>,
) -> PyResult<&'py PyDict> {
    let bounds_view = bounds.as_array();
    if bounds_view.shape().len() != 2 || bounds_view.shape()[0] != bounds_view.shape()[1] {
        return Err(PyValueError::new_err("bounds must be square"));
    }
    let n = bounds_view.shape()[0];
    let mut bounds_flat = Vec::with_capacity(n * n);
    for v in bounds_view.iter() {
        bounds_flat.push(*v);
    }
    let atomic = slice_i64(&atomic_numbers);
    if atomic.len() != n {
        return Err(PyValueError::new_err("atomic_numbers length mismatch"));
    }
    let bp_view = bond_pairs.as_array();
    if bp_view.shape().len() != 2 || bp_view.shape()[1] != 2 {
        return Err(PyValueError::new_err("bond_pairs must have shape [M,2]"));
    }
    let mut bond_set: Vec<(usize, usize)> = Vec::with_capacity(bp_view.shape()[0]);
    let mut seen_bonds: HashSet<(usize, usize)> = HashSet::new();
    for row in bp_view.outer_iter() {
        let a = row[0];
        let b = row[1];
        if a < 0 || b < 0 || a as usize >= n || b as usize >= n || a == b {
            continue;
        }
        let pair = if a < b {
            (a as usize, b as usize)
        } else {
            (b as usize, a as usize)
        };
        if seen_bonds.insert(pair) {
            bond_set.push(pair);
        }
    }
    bond_set.sort();
    let mut adjacency: BTreeMap<usize, Vec<usize>> = BTreeMap::new();
    for &(a, b) in &bond_set {
        adjacency.entry(a).or_default().push(b);
        adjacency.entry(b).or_default().push(a);
    }
    let mut angle_pairs: HashSet<(usize, usize)> = HashSet::new();
    for neighbors in adjacency.values_mut() {
        neighbors.sort();
        for i in 0..neighbors.len() {
            for j in (i + 1)..neighbors.len() {
                let a = neighbors[i];
                let b = neighbors[j];
                let pair = if a < b { (a, b) } else { (b, a) };
                angle_pairs.insert(pair);
            }
        }
    }
    let bond_lookup: HashSet<(usize, usize)> = seen_bonds;
    let heavy: Vec<usize> = atomic
        .iter()
        .enumerate()
        .filter_map(|(idx, &num)| if num > 1 { Some(idx) } else { None })
        .collect();
    let mut pair_first: Vec<i64> = Vec::new();
    let mut pair_second: Vec<i64> = Vec::new();
    let mut lower: Vec<f64> = Vec::new();
    for i_index in 0..heavy.len() {
        let first = heavy[i_index];
        for j_index in (i_index + 1)..heavy.len() {
            let second = heavy[j_index];
            let pair = if first < second {
                (first, second)
            } else {
                (second, first)
            };
            if bond_lookup.contains(&pair) || angle_pairs.contains(&pair) {
                continue;
            }
            let lb = bounds_flat[pair.1 * n + pair.0];
            if !lb.is_finite() || lb <= 0.0 {
                continue;
            }
            pair_first.push(pair.0 as i64);
            pair_second.push(pair.1 as i64);
            lower.push(lb);
        }
    }
    let d = PyDict::new(py);
    d.set_item("checked", true)?;
    d.set_item("pair_first", PyArray1::from_vec(py, pair_first))?;
    d.set_item("pair_second", PyArray1::from_vec(py, pair_second))?;
    d.set_item("lower_bounds", PyArray1::from_vec(py, lower))?;
    d.set_item("heavy_atom_count", heavy.len())?;
    d.set_item("bond_count", bond_set.len())?;
    d.set_item("angle_pair_count", angle_pairs.len())?;
    Ok(d)
}


struct BatchScopeOutcome {
    acc: Option<Accumulator>,
    cap_exceeded: Option<usize>,
    method: &'static str,
    evaluated: bool,
    occupied_receptor_cell_count: Option<usize>,
}

fn batch_internal_outcome(
    coords: &[[f64; 3]],
    radii: &[f64],
    role_ids: &[i64],
    role_count: i64,
    excluded: &[u8],
    original: &[i64],
    full_pair_count: usize,
    max_pair_checks: i64,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: usize,
    cell_size: f64,
    reach: i64,
) -> BatchScopeOutcome {
    let n = coords.len();
    let mut sparse_pairs = if full_pair_count == 0 {
        Vec::new()
    } else {
        internal_pairs(coords, excluded, cell_size, reach, true)
    };
    if full_pair_count > 0 && sparse_pairs.len() as i64 > max_pair_checks {
        return BatchScopeOutcome {
            acc: None,
            cap_exceeded: Some(sparse_pairs.len()),
            method: "cap_exceeded",
            evaluated: false,
            occupied_receptor_cell_count: None,
        };
    }
    if full_pair_count == 0 {
        sparse_pairs.clear();
    }
    let mut sparse_acc = Accumulator::new(
        severe_scale,
        contact_cutoff,
        max_reported,
        original.to_vec(),
        original.to_vec(),
    );
    for chunk in sparse_pairs.chunks(131_072) {
        sparse_acc.add_batch(chunk.iter().map(|&(i, j)| {
            internal_metric(i, j, coords, radii, role_ids, role_count)
        }));
    }
    sparse_acc.finalize();
    let (has_pairs, _, min_gap, _) = sparse_acc.metrics();
    let conclusive = has_pairs && min_gap.map(|g| g <= 0.0).unwrap_or(false);
    if full_pair_count == 0 {
        return BatchScopeOutcome {
            acc: Some(sparse_acc),
            cap_exceeded: None,
            method: "sparse",
            evaluated: false,
            occupied_receptor_cell_count: None,
        };
    }
    if conclusive {
        return BatchScopeOutcome {
            acc: Some(sparse_acc),
            cap_exceeded: None,
            method: "sparse",
            evaluated: true,
            occupied_receptor_cell_count: None,
        };
    }
    if (full_pair_count as i64) <= max_pair_checks {
        let brute_pairs = internal_pairs(coords, excluded, 1.0, 0, false);
        let mut brute_acc = Accumulator::new(
            severe_scale,
            contact_cutoff,
            max_reported,
            original.to_vec(),
            original.to_vec(),
        );
        for chunk in brute_pairs.chunks(131_072) {
            brute_acc.add_batch(chunk.iter().map(|&(i, j)| {
                internal_metric(i, j, coords, radii, role_ids, role_count)
            }));
        }
        brute_acc.finalize();
        return BatchScopeOutcome {
            acc: Some(brute_acc),
            cap_exceeded: None,
            method: "bruteforce_fallback",
            evaluated: true,
            occupied_receptor_cell_count: None,
        };
    }
    let _ = n;
    BatchScopeOutcome {
        acc: Some(sparse_acc),
        cap_exceeded: None,
        method: "unresolved_above_cap",
        evaluated: true,
        occupied_receptor_cell_count: None,
    }
}

fn batch_cross_outcome(
    lig_coords: &[[f64; 3]],
    lig_radii: &[f64],
    lig_roles: &[i64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    rec_roles: &[i64],
    lig_orig: &[i64],
    rec_orig: &[i64],
    receptor_role_count: i64,
    cells: &HashMap<(i64, i64, i64), Vec<usize>>,
    offsets: &[(i64, i64, i64)],
    cell_size: f64,
    max_candidate_pairs: i64,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: usize,
) -> BatchScopeOutcome {
    let full_pairs = lig_coords.len() * rec_coords.len();
    let occupied = cells.len();
    if full_pairs == 0 {
        let mut acc = Accumulator::new(
            severe_scale,
            contact_cutoff,
            max_reported,
            lig_orig.to_vec(),
            rec_orig.to_vec(),
        );
        acc.finalize();
        return BatchScopeOutcome {
            acc: Some(acc),
            cap_exceeded: None,
            method: "sparse",
            evaluated: false,
            occupied_receptor_cell_count: Some(occupied),
        };
    }
    let mut candidates: Vec<(usize, usize)> = Vec::new();
    let mut total: usize = 0;
    let mut cap: Option<usize> = None;
    'outer: for (lig_pos, coord) in lig_coords.iter().enumerate() {
        let key = cell_key(*coord, cell_size);
        for &(dx, dy, dz) in offsets {
            if let Some(bucket) = cells.get(&(key.0 + dx, key.1 + dy, key.2 + dz)) {
                for &rec_pos in bucket.iter() {
                    total += 1;
                    if total as i64 > max_candidate_pairs {
                        cap = Some(total);
                        break 'outer;
                    }
                    candidates.push((lig_pos, rec_pos));
                }
            }
        }
    }
    if let Some(observed) = cap {
        return BatchScopeOutcome {
            acc: None,
            cap_exceeded: Some(observed),
            method: "cap_exceeded",
            evaluated: false,
            occupied_receptor_cell_count: Some(occupied),
        };
    }
    let mut sparse_acc = Accumulator::new(
        severe_scale,
        contact_cutoff,
        max_reported,
        lig_orig.to_vec(),
        rec_orig.to_vec(),
    );
    sparse_acc.add_batch(candidates.iter().map(|&(i, j)| {
        cross_metric(
            i,
            j,
            lig_coords,
            lig_radii,
            lig_roles,
            rec_coords,
            rec_radii,
            rec_roles,
            receptor_role_count,
        )
    }));
    sparse_acc.finalize();
    let (has_pairs, _, min_gap, _) = sparse_acc.metrics();
    let conclusive = has_pairs && min_gap.map(|g| g <= 0.0).unwrap_or(false);
    if conclusive {
        return BatchScopeOutcome {
            acc: Some(sparse_acc),
            cap_exceeded: None,
            method: "sparse",
            evaluated: true,
            occupied_receptor_cell_count: Some(occupied),
        };
    }
    if (full_pairs as i64) <= max_candidate_pairs {
        let mut brute_acc = Accumulator::new(
            severe_scale,
            contact_cutoff,
            max_reported,
            lig_orig.to_vec(),
            rec_orig.to_vec(),
        );
        for lig_pos in 0..lig_coords.len() {
            brute_acc.add_batch((0..rec_coords.len()).map(|rec_pos| {
                cross_metric(
                    lig_pos,
                    rec_pos,
                    lig_coords,
                    lig_radii,
                    lig_roles,
                    rec_coords,
                    rec_radii,
                    rec_roles,
                    receptor_role_count,
                )
            }));
        }
        brute_acc.finalize();
        return BatchScopeOutcome {
            acc: Some(brute_acc),
            cap_exceeded: None,
            method: "bruteforce_fallback",
            evaluated: true,
            occupied_receptor_cell_count: None,
        };
    }
    BatchScopeOutcome {
        acc: Some(sparse_acc),
        cap_exceeded: None,
        method: "unresolved_above_cap",
        evaluated: true,
        occupied_receptor_cell_count: Some(occupied),
    }
}

fn scope_outcome_to_py(
    py: Python<'_>,
    outcome: &BatchScopeOutcome,
    extra: Option<(&str, PyObject)>,
) -> PyResult<PyObject> {
    if let Some(observed) = outcome.cap_exceeded {
        return Ok(cap_dict(py, observed)?.to_object(py));
    }
    let acc = outcome.acc.as_ref().expect("non-cap outcome has accumulator");
    Ok(write_acc_dict(py, acc, extra, None)?.to_object(py))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn p0_validity_batch_sparse<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray3<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    ligand_role_ids: PyReadonlyArray1<'py, i64>,
    ligand_role_count: i64,
    excluded_matrix: PyReadonlyArray2<'py, u8>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    receptor_role_ids: PyReadonlyArray1<'py, i64>,
    receptor_role_count: i64,
    ligand_original_indices: PyReadonlyArray1<'py, i64>,
    receptor_original_indices: PyReadonlyArray1<'py, i64>,
    receptor_present: bool,
    cell_size: f64,
    neighbor_reach: i64,
    max_ligand_pair_checks: i64,
    max_receptor_candidate_pairs: i64,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: i64,
) -> PyResult<PyObject> {
    let view = ligand_coordinates.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(PyValueError::new_err(
            "ligand_coordinates batch must have shape [P,N,3]",
        ));
    }
    let pose_count = shape[0];
    let atom_count = shape[1];
    let coords_batch: Vec<Vec<[f64; 3]>> = view
        .outer_iter()
        .map(|pose| {
            pose.outer_iter()
                .map(|row| [row[0], row[1], row[2]])
                .collect()
        })
        .collect();
    let radii = slice_f64(&ligand_radii);
    let role_ids = slice_i64(&ligand_role_ids);
    let orig = slice_i64(&ligand_original_indices);
    if radii.len() != atom_count || role_ids.len() != atom_count || orig.len() != atom_count {
        return Err(PyValueError::new_err("ligand batch length mismatch"));
    }
    let ex_view = excluded_matrix.as_array();
    if ex_view.shape() != [atom_count, atom_count] {
        return Err(PyValueError::new_err("excluded_matrix shape mismatch"));
    }
    let mut excluded = Vec::with_capacity(atom_count * atom_count);
    for v in ex_view.iter() {
        excluded.push(*v);
    }
    let mut full_internal_pairs: usize = 0;
    for i in 0..atom_count {
        for j in (i + 1)..atom_count {
            if excluded[i * atom_count + j] == 0 {
                full_internal_pairs += 1;
            }
        }
    }
    let rec_coords = coords3(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = slice_f64(&receptor_radii);
    let rec_roles = slice_i64(&receptor_role_ids);
    let rec_orig = slice_i64(&receptor_original_indices);
    if receptor_present {
        if rec_radii.len() != rec_coords.len()
            || rec_roles.len() != rec_coords.len()
            || rec_orig.len() != rec_coords.len()
        {
            return Err(PyValueError::new_err("receptor batch length mismatch"));
        }
    }
    let mut cells: HashMap<(i64, i64, i64), Vec<usize>> = HashMap::new();
    if receptor_present {
        for (pos, coord) in rec_coords.iter().enumerate() {
            cells.entry(cell_key(*coord, cell_size)).or_default().push(pos);
        }
    }
    let reach = neighbor_reach.max(0);
    let mut offsets: Vec<(i64, i64, i64)> = Vec::new();
    for dx in -reach..=reach {
        for dy in -reach..=reach {
            for dz in -reach..=reach {
                offsets.push((dx, dy, dz));
            }
        }
    }
    let max_reported = max_reported.max(0) as usize;
    let outcomes: Vec<(BatchScopeOutcome, Option<BatchScopeOutcome>)> = coords_batch
        .par_iter()
        .map(|pose| {
            let internal = batch_internal_outcome(
                pose,
                &radii,
                &role_ids,
                ligand_role_count,
                &excluded,
                &orig,
                full_internal_pairs,
                max_ligand_pair_checks,
                severe_scale,
                contact_cutoff,
                max_reported,
                cell_size,
                neighbor_reach,
            );
            let cross = if receptor_present {
                Some(batch_cross_outcome(
                    pose,
                    &radii,
                    &role_ids,
                    &rec_coords,
                    &rec_radii,
                    &rec_roles,
                    &orig,
                    &rec_orig,
                    receptor_role_count,
                    &cells,
                    &offsets,
                    cell_size,
                    max_receptor_candidate_pairs,
                    severe_scale,
                    contact_cutoff,
                    max_reported,
                ))
            } else {
                None
            };
            (internal, cross)
        })
        .collect();
    let output = PyList::empty(py);
    let occupied_cells = cells.len();
    for (internal, cross) in outcomes.iter() {
        let item = PyDict::new(py);
        let internal_obj = scope_outcome_to_py(py, internal, None)?;
        item.set_item("internal", internal_obj)?;
        item.set_item("internal_method", internal.method)?;
        item.set_item("internal_evaluated", internal.evaluated)?;
        item.set_item(
            "internal_occupied_receptor_cell_count",
            internal.occupied_receptor_cell_count,
        )?;
        match cross {
            Some(cross_outcome) => {
                let cross_obj = scope_outcome_to_py(
                    py,
                    cross_outcome,
                    Some((
                        "occupied_receptor_cell_count",
                        occupied_cells.into_py(py),
                    )),
                )?;
                item.set_item("cross", cross_obj)?;
                item.set_item("cross_method", cross_outcome.method)?;
                item.set_item("cross_evaluated", cross_outcome.evaluated)?;
                item.set_item(
                    "cross_occupied_receptor_cell_count",
                    cross_outcome.occupied_receptor_cell_count,
                )?;
            }
            None => {
                item.set_item("cross", py.None())?;
                item.set_item("cross_method", "none")?;
                item.set_item("cross_evaluated", false)?;
                item.set_item("cross_occupied_receptor_cell_count", None::<usize>)?;
            }
        }
        output.append(item)?;
    }
    let _ = pose_count;
    Ok(output.into_py(py))
}


#[pyfunction]
fn p0_validity_batch_posebusters<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray3<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    clash_cutoff: f64,
) -> PyResult<(PyObject, PyObject, PyObject)> {
    let view = ligand_coordinates.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(PyValueError::new_err(
            "ligand_coordinates batch must have shape [P,H,3]",
        ));
    }
    let pose_count = shape[0];
    let lig_count = shape[1];
    let lig_radii = slice_f64(&ligand_radii);
    let rec_coords = coords3(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = slice_f64(&receptor_radii);
    if lig_radii.len() != lig_count || rec_radii.len() != rec_coords.len() {
        return Err(PyValueError::new_err("posebusters batch length mismatch"));
    }
    let poses: Vec<Vec<[f64; 3]>> = view
        .outer_iter()
        .map(|pose| {
            pose.outer_iter()
                .map(|row| [row[0], row[1], row[2]])
                .collect()
        })
        .collect();
    let results: Vec<(f64, f64, i64)> = (0..pose_count)
        .into_par_iter()
        .map(|p| {
            let mut min_distance = f64::INFINITY;
            let mut min_ratio = f64::INFINITY;
            let mut clash_pair_count: i64 = 0;
            for i in 0..lig_count {
                for j in 0..rec_coords.len() {
                    let distance = dist_einsum(poses[p][i], rec_coords[j]);
                    let ratio = distance / (lig_radii[i] + rec_radii[j]);
                    if distance < min_distance {
                        min_distance = distance;
                    }
                    if ratio < min_ratio {
                        min_ratio = ratio;
                    }
                    if ratio < clash_cutoff {
                        clash_pair_count += 1;
                    }
                }
            }
            (min_distance, min_ratio, clash_pair_count)
        })
        .collect();
    let min_distances: Vec<f64> = results.iter().map(|r| r.0).collect();
    let min_ratios: Vec<f64> = results.iter().map(|r| r.1).collect();
    let clashes: Vec<i64> = results.iter().map(|r| r.2).collect();
    Ok((
        PyArray1::from_vec(py, min_distances).into_py(py),
        PyArray1::from_vec(py, min_ratios).into_py(py),
        PyArray1::from_vec(py, clashes).into_py(py),
    ))
}


#[pyfunction]
fn p0_validity_batch_dg_steric_clash<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray3<'py, f64>,
    pair_first: PyReadonlyArray1<'py, i64>,
    pair_second: PyReadonlyArray1<'py, i64>,
    lower_bounds: PyReadonlyArray1<'py, f64>,
    threshold: f64,
) -> PyResult<(PyObject, PyObject, PyObject)> {
    let view = ligand_coordinates.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(PyValueError::new_err(
            "ligand_coordinates batch must have shape [P,N,3]",
        ));
    }
    let pose_count = shape[0];
    let atom_count = shape[1];
    let first = slice_i64(&pair_first);
    let second = slice_i64(&pair_second);
    let bounds = slice_f64(&lower_bounds);
    if first.len() != second.len() || first.len() != bounds.len() {
        return Err(PyValueError::new_err("dg_steric_clash length mismatch"));
    }
    for k in 0..first.len() {
        if first[k] < 0 || second[k] < 0 || first[k] as usize >= atom_count || second[k] as usize >= atom_count {
            return Err(PyValueError::new_err("dg_steric_clash index out of range"));
        }
    }
    let poses: Vec<Vec<[f64; 3]>> = view
        .outer_iter()
        .map(|pose| {
            pose.outer_iter()
                .map(|row| [row[0], row[1], row[2]])
                .collect()
        })
        .collect();
    let results: Vec<(u8, i64, f64)> = (0..pose_count)
        .into_par_iter()
        .map(|p| {
            if first.is_empty() {
                return (1u8, 0i64, f64::NAN);
            }
            let mut clash_count: i64 = 0;
            let mut min_bpe = f64::INFINITY;
            for k in 0..first.len() {
                let i = first[k] as usize;
                let j = second[k] as usize;
                let distance = dist_einsum(poses[p][i], poses[p][j]);
                let lower = bounds[k];
                let bpe = if distance >= lower {
                    0.0
                } else {
                    (distance - lower) / lower
                };
                if bpe < min_bpe {
                    min_bpe = bpe;
                }
                if bpe < -threshold {
                    clash_count += 1;
                }
            }
            ((clash_count == 0) as u8, clash_count, min_bpe)
        })
        .collect();
    let passed: Vec<u8> = results.iter().map(|r| r.0).collect();
    let clashes: Vec<i64> = results.iter().map(|r| r.1).collect();
    let min_bpes: Vec<f64> = results.iter().map(|r| r.2).collect();
    Ok((
        PyArray1::from_vec(py, passed).into_py(py),
        PyArray1::from_vec(py, clashes).into_py(py),
        PyArray1::from_vec(py, min_bpes).into_py(py),
    ))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(p0_validity_internal_sparse, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_internal_bruteforce, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_cross_sparse, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_cross_bruteforce, module)?)?;
    module.add_function(wrap_pyfunction!(
        p0_validity_posebusters_minimum_distance,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(p0_validity_dg_steric_clash, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_dg_topology, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_batch_sparse, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_batch_posebusters, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_batch_dg_steric_clash, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_batch_full, module)?)?;
    module.add_function(wrap_pyfunction!(p0_validity_batch_coordinate_identities, module)?)?;
    module.add("P0_VALIDITY_RUST_KERNEL_ID", P0_VALIDITY_RUST_KERNEL_ID)?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Step 13-16: single full batch call (scopes + PoseBusters + DG clash).
// ---------------------------------------------------------------------------

struct FullPoseOutcome {
    internal: BatchScopeOutcome,
    cross: Option<BatchScopeOutcome>,
    posebusters: Option<(f64, f64, i64)>,
    dg: Option<(bool, i64, f64)>,
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn p0_validity_batch_full<'py>(
    py: Python<'py>,
    active_coordinates: PyReadonlyArray3<'py, f64>,
    full_coordinates: PyReadonlyArray3<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    ligand_role_ids: PyReadonlyArray1<'py, i64>,
    ligand_role_count: i64,
    excluded_matrix: PyReadonlyArray2<'py, u8>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    receptor_role_ids: PyReadonlyArray1<'py, i64>,
    receptor_role_count: i64,
    ligand_original_indices: PyReadonlyArray1<'py, i64>,
    receptor_original_indices: PyReadonlyArray1<'py, i64>,
    receptor_present: bool,
    cell_size: f64,
    neighbor_reach: i64,
    max_ligand_pair_checks: i64,
    max_receptor_candidate_pairs: i64,
    severe_scale: f64,
    contact_cutoff: f64,
    max_reported: i64,
    posebusters_ligand_indices: PyReadonlyArray1<'py, i64>,
    posebusters_ligand_radii: PyReadonlyArray1<'py, f64>,
    posebusters_receptor_coordinates: PyReadonlyArray2<'py, f64>,
    posebusters_receptor_radii: PyReadonlyArray1<'py, f64>,
    posebusters_cutoff: f64,
    dg_pair_first: PyReadonlyArray1<'py, i64>,
    dg_pair_second: PyReadonlyArray1<'py, i64>,
    dg_lower_bounds: PyReadonlyArray1<'py, f64>,
    dg_threshold: f64,
) -> PyResult<PyObject> {
    let active_view = active_coordinates.as_array();
    let active_shape = active_view.shape();
    if active_shape.len() != 3 || active_shape[2] != 3 {
        return Err(PyValueError::new_err("active_coordinates must have shape [P,N,3]"));
    }
    let full_view = full_coordinates.as_array();
    let full_shape = full_view.shape();
    if full_shape.len() != 3 || full_shape[2] != 3 || full_shape[0] != active_shape[0] {
        return Err(PyValueError::new_err("full_coordinates must have shape [P,M,3]"));
    }
    let pose_count = active_shape[0];
    let atom_count = active_shape[1];
    let full_atom_count = full_shape[1];
    let active_poses: Vec<Vec<[f64; 3]>> = active_view
        .outer_iter()
        .map(|pose| pose.outer_iter().map(|row| [row[0], row[1], row[2]]).collect())
        .collect();
    let full_poses: Vec<Vec<[f64; 3]>> = full_view
        .outer_iter()
        .map(|pose| pose.outer_iter().map(|row| [row[0], row[1], row[2]]).collect())
        .collect();
    let radii = slice_f64(&ligand_radii);
    let role_ids = slice_i64(&ligand_role_ids);
    let orig = slice_i64(&ligand_original_indices);
    if radii.len() != atom_count || role_ids.len() != atom_count || orig.len() != atom_count {
        return Err(PyValueError::new_err("ligand batch length mismatch"));
    }
    let ex_view = excluded_matrix.as_array();
    if ex_view.shape() != [atom_count, atom_count] {
        return Err(PyValueError::new_err("excluded_matrix shape mismatch"));
    }
    let mut excluded = Vec::with_capacity(atom_count * atom_count);
    for v in ex_view.iter() {
        excluded.push(*v);
    }
    let mut full_internal_pairs: usize = 0;
    for i in 0..atom_count {
        for j in (i + 1)..atom_count {
            if excluded[i * atom_count + j] == 0 {
                full_internal_pairs += 1;
            }
        }
    }
    let rec_coords = coords3(receptor_coordinates, "receptor_coordinates")?;
    let rec_radii = slice_f64(&receptor_radii);
    let rec_roles = slice_i64(&receptor_role_ids);
    let rec_orig = slice_i64(&receptor_original_indices);
    if receptor_present
        && (rec_radii.len() != rec_coords.len()
            || rec_roles.len() != rec_coords.len()
            || rec_orig.len() != rec_coords.len())
    {
        return Err(PyValueError::new_err("receptor batch length mismatch"));
    }
    let mut cells: HashMap<(i64, i64, i64), Vec<usize>> = HashMap::new();
    if receptor_present {
        for (pos, coord) in rec_coords.iter().enumerate() {
            cells.entry(cell_key(*coord, cell_size)).or_default().push(pos);
        }
    }
    let reach = neighbor_reach.max(0);
    let mut offsets: Vec<(i64, i64, i64)> = Vec::new();
    for dx in -reach..=reach {
        for dy in -reach..=reach {
            for dz in -reach..=reach {
                offsets.push((dx, dy, dz));
            }
        }
    }
    let max_reported = max_reported.max(0) as usize;
    let pb_lig_indices = slice_i64(&posebusters_ligand_indices);
    let pb_lig_radii = slice_f64(&posebusters_ligand_radii);
    let pb_rec_coords = coords3(posebusters_receptor_coordinates, "posebusters_receptor_coordinates")?;
    let pb_rec_radii = slice_f64(&posebusters_receptor_radii);
    let pb_enabled = !pb_lig_indices.is_empty()
        && pb_lig_indices.len() == pb_lig_radii.len()
        && !pb_rec_coords.is_empty()
        && pb_rec_coords.len() == pb_rec_radii.len();
    if pb_enabled {
        for &idx in &pb_lig_indices {
            if idx < 0 || idx as usize >= full_atom_count {
                return Err(PyValueError::new_err("posebusters ligand index out of range"));
            }
        }
    }
    let dg_first = slice_i64(&dg_pair_first);
    let dg_second = slice_i64(&dg_pair_second);
    let dg_bounds = slice_f64(&dg_lower_bounds);
    let dg_enabled = !dg_first.is_empty();
    if dg_enabled {
        if dg_first.len() != dg_second.len() || dg_first.len() != dg_bounds.len() {
            return Err(PyValueError::new_err("dg_steric_clash length mismatch"));
        }
        for k in 0..dg_first.len() {
            if dg_first[k] < 0
                || dg_second[k] < 0
                || dg_first[k] as usize >= full_atom_count
                || dg_second[k] as usize >= full_atom_count
            {
                return Err(PyValueError::new_err("dg_steric_clash index out of range"));
            }
        }
    }
    let outcomes: Vec<FullPoseOutcome> = (0..pose_count)
        .into_par_iter()
        .map(|p| {
            let internal = batch_internal_outcome(
                &active_poses[p],
                &radii,
                &role_ids,
                ligand_role_count,
                &excluded,
                &orig,
                full_internal_pairs,
                max_ligand_pair_checks,
                severe_scale,
                contact_cutoff,
                max_reported,
                cell_size,
                neighbor_reach,
            );
            let cross = if receptor_present {
                Some(batch_cross_outcome(
                    &active_poses[p],
                    &radii,
                    &role_ids,
                    &rec_coords,
                    &rec_radii,
                    &rec_roles,
                    &orig,
                    &rec_orig,
                    receptor_role_count,
                    &cells,
                    &offsets,
                    cell_size,
                    max_receptor_candidate_pairs,
                    severe_scale,
                    contact_cutoff,
                    max_reported,
                ))
            } else {
                None
            };
            let posebusters = if pb_enabled {
                let mut min_distance = f64::INFINITY;
                let mut min_ratio = f64::INFINITY;
                let mut clash_count: i64 = 0;
                for (local_i, &raw_idx) in pb_lig_indices.iter().enumerate() {
                    let point = full_poses[p][raw_idx as usize];
                    for j in 0..pb_rec_coords.len() {
                        let distance = dist_einsum(point, pb_rec_coords[j]);
                        let ratio = distance / (pb_lig_radii[local_i] + pb_rec_radii[j]);
                        if distance < min_distance {
                            min_distance = distance;
                        }
                        if ratio < min_ratio {
                            min_ratio = ratio;
                        }
                        if ratio < posebusters_cutoff {
                            clash_count += 1;
                        }
                    }
                }
                Some((min_distance, min_ratio, clash_count))
            } else {
                None
            };
            let dg = if dg_enabled {
                let mut clash_count: i64 = 0;
                let mut min_bpe = f64::INFINITY;
                for k in 0..dg_first.len() {
                    let i = dg_first[k] as usize;
                    let j = dg_second[k] as usize;
                    let distance = dist_einsum(full_poses[p][i], full_poses[p][j]);
                    let lower = dg_bounds[k];
                    let bpe = if distance >= lower {
                        0.0
                    } else {
                        (distance - lower) / lower
                    };
                    if bpe < min_bpe {
                        min_bpe = bpe;
                    }
                    if bpe < -dg_threshold {
                        clash_count += 1;
                    }
                }
                Some((clash_count == 0, clash_count, min_bpe))
            } else {
                None
            };
            FullPoseOutcome {
                internal,
                cross,
                posebusters,
                dg,
            }
        })
        .collect();
    let output = PyList::empty(py);
    let occupied_cells = cells.len();
    for outcome in &outcomes {
        let item = PyDict::new(py);
        let internal_obj = scope_outcome_to_py(py, &outcome.internal, None)?;
        item.set_item("internal", internal_obj)?;
        item.set_item("internal_method", outcome.internal.method)?;
        item.set_item("internal_evaluated", outcome.internal.evaluated)?;
        item.set_item(
            "internal_occupied_receptor_cell_count",
            outcome.internal.occupied_receptor_cell_count,
        )?;
        match &outcome.cross {
            Some(cross_outcome) => {
                let cross_obj = scope_outcome_to_py(
                    py,
                    cross_outcome,
                    Some(("occupied_receptor_cell_count", occupied_cells.into_py(py))),
                )?;
                item.set_item("cross", cross_obj)?;
                item.set_item("cross_method", cross_outcome.method)?;
                item.set_item("cross_evaluated", cross_outcome.evaluated)?;
                item.set_item(
                    "cross_occupied_receptor_cell_count",
                    cross_outcome.occupied_receptor_cell_count,
                )?;
            }
            None => {
                item.set_item("cross", py.None())?;
                item.set_item("cross_method", "none")?;
                item.set_item("cross_evaluated", false)?;
                item.set_item("cross_occupied_receptor_cell_count", None::<usize>)?;
            }
        }
        match outcome.posebusters {
            Some((md, mr, clashes)) => {
                let pb = PyDict::new(py);
                pb.set_item("min_distance_angstrom", md)?;
                pb.set_item("min_ratio", mr)?;
                pb.set_item("clash_pair_count", clashes)?;
                item.set_item("posebusters", pb)?;
            }
            None => {
                item.set_item("posebusters", py.None())?;
            }
        }
        match outcome.dg {
            Some((passed, clashes, min_bpe)) => {
                let dg = PyDict::new(py);
                dg.set_item("passed", passed)?;
                dg.set_item("clash_pair_count", clashes)?;
                dg.set_item("min_bound_percent_error", min_bpe)?;
                item.set_item("dg", dg)?;
            }
            None => {
                item.set_item("dg", py.None())?;
            }
        }
        output.append(item)?;
    }
    Ok(output.into_py(py))
}

// ---------------------------------------------------------------------------
// Step 13-16: batch Python-compatible coordinate identity SHA-256.
// ---------------------------------------------------------------------------

fn python_float_hex(value: f64) -> String {
    let bits = value.to_bits();
    let sign = if (bits >> 63) != 0 { "-" } else { "" };
    let exponent_bits = ((bits >> 52) & 0x7ff) as i64;
    let fraction = bits & ((1u64 << 52) - 1);
    if exponent_bits == 0 && fraction == 0 {
        return format!("{}0x0.0p+0", sign);
    }
    if exponent_bits == 0 {
        return format!("{}0x0.{:013x}p-1022", sign, fraction);
    }
    let unbiased = exponent_bits - 1023;
    let exponent_sign = if unbiased >= 0 { "+" } else { "-" };
    format!(
        "{}0x1.{:013x}p{}{}",
        sign,
        fraction,
        exponent_sign,
        unbiased.abs()
    )
}

#[pyfunction]
fn p0_validity_batch_coordinate_identities(
    coordinates: PyReadonlyArray3<'_, f64>,
    schema_id: &str,
) -> PyResult<Vec<String>> {
    let view = coordinates.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(PyValueError::new_err("coordinates must have shape [P,N,3]"));
    }
    let pose_count = shape[0];
    let atom_count = shape[1];
    let schema_json = serde_json_compat_string(schema_id);
    let shape_json = format!("[{},3]", atom_count);
    let poses: Vec<Vec<[f64; 3]>> = view
        .outer_iter()
        .map(|pose| {
            pose.outer_iter()
                .map(|row| [row[0], row[1], row[2]])
                .collect()
        })
        .collect();
    use sha2::{Digest, Sha256};
    let digests: Vec<String> = (0..pose_count)
        .into_par_iter()
        .map(|p| {
            let mut payload = String::with_capacity(64 + atom_count * 32);
            payload.push_str("{\"schema_id\":");
            payload.push_str(&schema_json);
            payload.push_str(",\"shape\":");
            payload.push_str(&shape_json);
            payload.push_str(",\"values_hex\":[");
            for (idx, point) in poses[p].iter().enumerate() {
                if idx > 0 {
                    payload.push(',');
                }
                payload.push('"');
                payload.push_str(&python_float_hex(point[0]));
                payload.push('"');
                payload.push(',');
                payload.push('"');
                payload.push_str(&python_float_hex(point[1]));
                payload.push('"');
                payload.push(',');
                payload.push('"');
                payload.push_str(&python_float_hex(point[2]));
                payload.push('"');
            }
            payload.push_str("]}");
            let mut hasher = Sha256::new();
            hasher.update(payload.as_bytes());
            format!("{:x}", hasher.finalize())
        })
        .collect();
    Ok(digests)
}

fn serde_json_compat_string(value: &str) -> String {
    let mut out = String::with_capacity(value.len() + 2);
    out.push('"');
    for ch in value.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c if (c as u32) > 0x7e => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}
