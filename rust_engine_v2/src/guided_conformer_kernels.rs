//! Native hot-path kernels for interaction-guided placement and conformer
//! preparation (step13-12-W3).
//!
//! Only synthetic/geometry numerics are executed here.  All functions accept
//! contiguous float64 NumPy arrays, validate shapes/finiteness fail-closed and
//! return freshly allocated NumPy outputs.  No network, filesystem or global
//! mutable state is used.

use numpy::{PyArray1, PyArray2, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;
use sha2::{Digest, Sha256};

pub const GUIDED_CONFORMER_KERNELS_ID: &str =
    "betelgeuze.engine_v2.guided_conformer_kernels/1.0.0";
const COUNTER_PRNG_ID: &str = "sha256_counter_uniform_binary64/1.0.0";
const MAX_MULTI_ANCHOR_MATCHES_PER_LANE: usize = 64;
const MULTI_ANCHOR_ROTATION_SV_THRESHOLD: f64 = 1.0e-10;
const MULTI_ANCHOR_PAIR_NORM_THRESHOLD: f64 = 1.0e-10;
const ROTATION_ORTHOGONAL_ATOL: f64 = 1.0e-10;
const ROTATION_DET_ATOL: f64 = 1.0e-10;
const DIVERSITY_EPSILON: f64 = 1.0e-12;

type Vec3 = [f64; 3];
type Mat3 = [[f64; 3]; 3];

fn invalid(message: impl Into<String>) -> PyErr {
    PyValueError::new_err(message.into())
}

fn finite_rows3(
    array: PyReadonlyArray2<'_, f64>,
    name: &str,
) -> PyResult<Vec<Vec3>> {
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

fn matrix3(array: PyReadonlyArray2<'_, f64>, name: &str) -> PyResult<Mat3> {
    let view = array.as_array();
    if view.shape() != [3, 3] {
        return Err(invalid(format!("{name} must have shape [3,3]")));
    }
    let mut out = [[0.0; 3]; 3];
    for i in 0..3 {
        for j in 0..3 {
            let value = view[[i, j]];
            if !value.is_finite() {
                return Err(invalid(format!("{name} must be finite")));
            }
            out[i][j] = value;
        }
    }
    Ok(out)
}

fn vector3(array: PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec3> {
    let slice = array
        .as_slice()
        .map_err(|_| invalid(format!("{name} must be contiguous")))?;
    if slice.len() != 3 || slice.iter().any(|value| !value.is_finite()) {
        return Err(invalid(format!("{name} must be finite length 3")));
    }
    Ok([slice[0], slice[1], slice[2]])
}

fn readonly_i64(array: PyReadonlyArray1<'_, i64>, name: &str) -> PyResult<Vec<i64>> {
    let slice = array
        .as_slice()
        .map_err(|_| invalid(format!("{name} must be contiguous")))?;
    Ok(slice.to_vec())
}

fn readonly_f64(array: PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec<f64>> {
    let slice = array
        .as_slice()
        .map_err(|_| invalid(format!("{name} must be contiguous")))?;
    if slice.iter().any(|value| !value.is_finite()) {
        return Err(invalid(format!("{name} must be finite")));
    }
    Ok(slice.to_vec())
}

fn conformers3d(
    array: PyReadonlyArray3<'_, f64>,
    name: &str,
) -> PyResult<Vec<Vec<Vec3>>> {
    let view = array.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(invalid(format!("{name} must have shape [K,N,3]")));
    }
    let mut out = Vec::with_capacity(shape[0]);
    for k in 0..shape[0] {
        let mut conf = Vec::with_capacity(shape[1]);
        for i in 0..shape[1] {
            let values = [view[[k, i, 0]], view[[k, i, 1]], view[[k, i, 2]]];
            if values.iter().any(|value| !value.is_finite()) {
                return Err(invalid(format!("{name} must be finite")));
            }
            conf.push(values);
        }
        out.push(conf);
    }
    Ok(out)
}

fn validate_heavy_indices(
    heavy_indices: &[i64],
    atom_count: usize,
    name: &str,
    allow_empty: bool,
) -> PyResult<Vec<usize>> {
    if heavy_indices.is_empty() && !allow_empty {
        return Err(invalid(format!("{name} must not be empty")));
    }
    let mut out = Vec::with_capacity(heavy_indices.len());
    for &value in heavy_indices {
        if value < 0 || (value as usize) >= atom_count {
            return Err(invalid(format!("{name} index out of bounds")));
        }
        out.push(value as usize);
    }
    Ok(out)
}

fn array1<'py>(py: Python<'py>, values: Vec<f64>) -> &'py PyArray1<f64> {
    PyArray1::from_vec(py, values)
}

fn array2_rows<'py>(
    py: Python<'py>,
    rows: &[Vec3],
) -> PyResult<&'py PyArray2<f64>> {
    let mut flat = Vec::with_capacity(rows.len() * 3);
    for row in rows {
        flat.extend_from_slice(row);
    }
    PyArray1::from_vec(py, flat)
        .reshape([rows.len(), 3])
        .map_err(|error| invalid(error.to_string()))
}

fn array2_square<'py>(
    py: Python<'py>,
    flat: Vec<f64>,
    size: usize,
) -> PyResult<&'py PyArray2<f64>> {
    PyArray1::from_vec(py, flat)
        .reshape([size, size])
        .map_err(|error| invalid(error.to_string()))
}

fn array3_rows<'py>(
    py: Python<'py>,
    rows: &[Vec3],
) -> PyResult<&'py PyArray2<f64>> {
    array2_rows(py, rows)
}

// ---------------- linear algebra helpers ----------------

fn add3(a: Vec3, b: Vec3) -> Vec3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

fn sub3(a: Vec3, b: Vec3) -> Vec3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn scale3(a: Vec3, s: f64) -> Vec3 {
    [a[0] * s, a[1] * s, a[2] * s]
}

fn dot3(a: Vec3, b: Vec3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn cross3(a: Vec3, b: Vec3) -> Vec3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

fn norm3(a: Vec3) -> f64 {
    dot3(a, a).sqrt()
}

fn mean_rows(points: &[Vec3]) -> Vec3 {
    let mut sum = [0.0; 3];
    for p in points {
        sum[0] += p[0];
        sum[1] += p[1];
        sum[2] += p[2];
    }
    let inv = 1.0 / points.len() as f64;
    [sum[0] * inv, sum[1] * inv, sum[2] * inv]
}

fn mat3_mul(a: &Mat3, b: &Mat3) -> Mat3 {
    let mut out = [[0.0; 3]; 3];
    for i in 0..3 {
        for j in 0..3 {
            out[i][j] = a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j];
        }
    }
    out
}

fn mat3_transpose(a: &Mat3) -> Mat3 {
    let mut out = [[0.0; 3]; 3];
    for i in 0..3 {
        for j in 0..3 {
            out[i][j] = a[j][i];
        }
    }
    out
}

fn mat3_det(a: &Mat3) -> f64 {
    a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
        - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
        + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0])
}

fn mat3_vec_mul(a: &Mat3, v: Vec3) -> Vec3 {
    [
        a[0][0] * v[0] + a[0][1] * v[1] + a[0][2] * v[2],
        a[1][0] * v[0] + a[1][1] * v[1] + a[1][2] * v[2],
        a[2][0] * v[0] + a[2][1] * v[1] + a[2][2] * v[2],
    ]
}

fn row_apply_transpose(point: Vec3, rotation: &Mat3) -> Vec3 {
    // point (row) @ rotation.T == rotation @ point
    mat3_vec_mul(rotation, point)
}

fn row_apply(point: Vec3, rotation: &Mat3) -> Vec3 {
    // point (row) @ rotation
    [
        point[0] * rotation[0][0]
            + point[1] * rotation[1][0]
            + point[2] * rotation[2][0],
        point[0] * rotation[0][1]
            + point[1] * rotation[1][1]
            + point[2] * rotation[2][1],
        point[0] * rotation[0][2]
            + point[1] * rotation[1][2]
            + point[2] * rotation[2][2],
    ]
}

fn identity3() -> Mat3 {
    [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
}

fn jacobi_eigen_symmetric<const N: usize>(
    mut matrix: [[f64; N]; N],
) -> ([f64; N], [[f64; N]; N]) {
    let mut vectors = [[0.0; N]; N];
    for i in 0..N {
        vectors[i][i] = 1.0;
    }
    for _ in 0..128 {
        let mut max_off = 0.0f64;
        for p in 0..N {
            for q in (p + 1)..N {
                let value = matrix[p][q].abs();
                if value > max_off {
                    max_off = value;
                }
            }
        }
        if max_off < 1.0e-30 {
            break;
        }
        for p in 0..N {
            for q in (p + 1)..N {
                let apq = matrix[p][q];
                if apq.abs() < 1.0e-32 {
                    continue;
                }
                let theta = 0.5 * (2.0 * apq).atan2(matrix[q][q] - matrix[p][p]);
                let c = theta.cos();
                let s = theta.sin();
                for k in 0..N {
                    if k == p || k == q {
                        continue;
                    }
                    let akp = matrix[k][p];
                    let akq = matrix[k][q];
                    let new_kp = c * akp - s * akq;
                    let new_kq = s * akp + c * akq;
                    matrix[k][p] = new_kp;
                    matrix[p][k] = new_kp;
                    matrix[k][q] = new_kq;
                    matrix[q][k] = new_kq;
                }
                let app = matrix[p][p];
                let aqq = matrix[q][q];
                matrix[p][p] = c * c * app - 2.0 * s * c * apq + s * s * aqq;
                matrix[q][q] = s * s * app + 2.0 * s * c * apq + c * c * aqq;
                matrix[p][q] = 0.0;
                matrix[q][p] = 0.0;
                for i in 0..N {
                    let vip = vectors[i][p];
                    let viq = vectors[i][q];
                    vectors[i][p] = c * vip - s * viq;
                    vectors[i][q] = s * vip + c * viq;
                }
            }
        }
    }
    let mut eigenvalues = [0.0; N];
    for i in 0..N {
        eigenvalues[i] = matrix[i][i];
    }
    (eigenvalues, vectors)
}

fn centered_covariance(
    left: &[Vec3],
    right: &[Vec3],
) -> Mat3 {
    let mut h = [[0.0; 3]; 3];
    for (p, q) in left.iter().zip(right.iter()) {
        for a in 0..3 {
            for b in 0..3 {
                h[a][b] += p[a] * q[b];
            }
        }
    }
    h
}

fn horn_column_rotation_from_covariance(h: &Mat3) -> Mat3 {
    let sxx = h[0][0];
    let sxy = h[0][1];
    let sxz = h[0][2];
    let syx = h[1][0];
    let syy = h[1][1];
    let syz = h[1][2];
    let szx = h[2][0];
    let szy = h[2][1];
    let szz = h[2][2];
    let k = [
        [
            sxx + syy + szz,
            syz - szy,
            szx - sxz,
            sxy - syx,
        ],
        [
            syz - szy,
            sxx - syy - szz,
            sxy + syx,
            szx + sxz,
        ],
        [
            szx - sxz,
            sxy + syx,
            -sxx + syy - szz,
            syz + szy,
        ],
        [
            sxy - syx,
            szx + sxz,
            syz + szy,
            -sxx - syy + szz,
        ],
    ];
    let (eigenvalues, vectors) = jacobi_eigen_symmetric::<4>(k);
    let mut best = 0usize;
    for i in 1..4 {
        if eigenvalues[i] > eigenvalues[best] {
            best = i;
        }
    }
    let mut q = [
        vectors[0][best],
        vectors[1][best],
        vectors[2][best],
        vectors[3][best],
    ];
    let q_norm = (q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]).sqrt();
    if q_norm > 0.0 && q_norm.is_finite() {
        for value in &mut q {
            *value /= q_norm;
        }
    } else {
        q = [1.0, 0.0, 0.0, 0.0];
    }
    let (w, x, y, z) = (q[0], q[1], q[2], q[3]);
    [
        [
            1.0 - 2.0 * (y * y + z * z),
            2.0 * (x * y - z * w),
            2.0 * (x * z + y * w),
        ],
        [
            2.0 * (x * y + z * w),
            1.0 - 2.0 * (x * x + z * z),
            2.0 * (y * z - x * w),
        ],
        [
            2.0 * (x * z - y * w),
            2.0 * (y * z + x * w),
            1.0 - 2.0 * (x * x + y * y),
        ],
    ]
}

fn kabsch_column_rotation(
    left_centered: &[Vec3],
    right_centered: &[Vec3],
) -> Mat3 {
    let h = centered_covariance(left_centered, right_centered);
    horn_column_rotation_from_covariance(&h)
}

fn second_singular_value(h: &Mat3) -> f64 {
    // singular values of H are sqrt of eigenvalues of H^T H
    let mut ata = [[0.0; 3]; 3];
    for a in 0..3 {
        for b in 0..3 {
            let mut value = 0.0;
            for k in 0..3 {
                value += h[k][a] * h[k][b];
            }
            ata[a][b] = value;
        }
    }
    let (mut eigenvalues, _) = jacobi_eigen_symmetric::<3>(ata);
    eigenvalues.sort_by(|a, b| b.partial_cmp(a).unwrap_or(std::cmp::Ordering::Equal));
    eigenvalues
        .get(1)
        .copied()
        .unwrap_or(0.0)
        .max(0.0)
        .sqrt()
}

fn rotation_between(first: Vec3, second: Vec3) -> Result<Mat3, String> {
    let first_norm = norm3(first);
    let second_norm = norm3(second);
    if first_norm == 0.0 || second_norm == 0.0 {
        return Err("rotation_between zero vector".to_string());
    }
    let source = scale3(first, 1.0 / first_norm);
    let target = scale3(second, 1.0 / second_norm);
    let cross = cross3(source, target);
    let sine = norm3(cross);
    let cosine = dot3(source, target);
    let identity = identity3();
    if sine <= 1.0e-12 {
        if cosine > 0.0 {
            return Ok(identity);
        }
        let basis = if source[0].abs() > 0.8 {
            [0.0, 1.0, 0.0]
        } else {
            [1.0, 0.0, 0.0]
        };
        let axis_raw = cross3(source, basis);
        let axis_norm = norm3(axis_raw);
        if axis_norm == 0.0 {
            return Err("rotation_between degenerate axis".to_string());
        }
        let axis = scale3(axis_raw, 1.0 / axis_norm);
        let mut out = [[0.0; 3]; 3];
        for i in 0..3 {
            for j in 0..3 {
                out[i][j] = 2.0 * axis[i] * axis[j] - identity[i][j];
            }
        }
        return Ok(out);
    }
    let axis = scale3(cross, 1.0 / sine);
    let skew = [
        [0.0, -axis[2], axis[1]],
        [axis[2], 0.0, -axis[0]],
        [-axis[1], axis[0], 0.0],
    ];
    let skew2 = mat3_mul(&skew, &skew);
    let mut out = [[0.0; 3]; 3];
    for i in 0..3 {
        for j in 0..3 {
            out[i][j] = identity[i][j] + sine * skew[i][j] + (1.0 - cosine) * skew2[i][j];
        }
    }
    Ok(out)
}

fn proper_rotation_valid(rotation: &Mat3) -> bool {
    let transpose = mat3_transpose(rotation);
    let product = mat3_mul(&transpose, rotation);
    let mut max_error = 0.0f64;
    for i in 0..3 {
        for j in 0..3 {
            let expected = if i == j { 1.0 } else { 0.0 };
            let error = (product[i][j] - expected).abs();
            if error > max_error {
                max_error = error;
            }
        }
    }
    max_error <= ROTATION_ORTHOGONAL_ATOL
        && (mat3_det(rotation) - 1.0).abs() <= ROTATION_DET_ATOL
}

fn counter_uniform(seed: i64, proposal_index: i64, domain: &str, counter: i64) -> f64 {
    let payload = format!(
        "{{\"counter\":{},\"domain\":\"{}\",\"prng_id\":\"{}\",\"proposal_index\":{},\"seed\":{}}}",
        counter, domain, COUNTER_PRNG_ID, proposal_index, seed
    );
    let mut hasher = Sha256::new();
    hasher.update(payload.as_bytes());
    let digest = hasher.finalize();
    let mut bytes = [0u8; 8];
    bytes.copy_from_slice(&digest[..8]);
    let integer = u64::from_be_bytes(bytes);
    ((integer as f64) + 0.5) / 18446744073709551616.0
}

fn pick_index(
    length: usize,
    seed: i64,
    proposal_index: i64,
    domain: &str,
) -> Result<usize, String> {
    if length == 0 {
        return Err("guided anchor collection is empty".to_string());
    }
    let value = counter_uniform(seed, proposal_index, domain, 0);
    let raw = (value * length as f64) as i64;
    let bounded = raw.clamp(0, length.saturating_sub(1) as i64) as usize;
    Ok(bounded)
}

fn bounded_flat_indices(
    length: usize,
    seed: i64,
    proposal_index: i64,
    domain: &str,
) -> Vec<usize> {
    if length <= MAX_MULTI_ANCHOR_MATCHES_PER_LANE {
        return (0..length).collect();
    }
    let target = MAX_MULTI_ANCHOR_MATCHES_PER_LANE;
    let mut selected = std::collections::BTreeSet::new();
    for counter in 0..(target * 4) {
        let value = counter_uniform(seed, proposal_index, domain, counter as i64);
        let raw = (value * length as f64) as i64;
        let index = raw.clamp(0, length.saturating_sub(1) as i64) as usize;
        selected.insert(index);
        if selected.len() == target {
            break;
        }
    }
    if selected.len() < target {
        for index in 0..length {
            selected.insert(index);
            if selected.len() == target {
                break;
            }
        }
    }
    selected.into_iter().collect()
}

fn unit_toward_pocket(
    receptor_coordinate: Vec3,
    pocket_center: Vec3,
    seed: i64,
    proposal_index: i64,
) -> Result<Vec3, String> {
    let direction = sub3(pocket_center, receptor_coordinate);
    let norm = norm3(direction);
    if norm > 1.0e-12 {
        return Ok(scale3(direction, 1.0 / norm));
    }
    let mut values = [0.0; 3];
    for counter in 0..3 {
        values[counter] = 2.0
            * counter_uniform(
                seed,
                proposal_index,
                "guided-degenerate-direction",
                counter as i64,
            )
            - 1.0;
    }
    let values_norm = norm3(values);
    if values_norm == 0.0 {
        return Err("degenerate direction random vector is zero".to_string());
    }
    Ok(scale3(values, 1.0 / values_norm))
}

// ---------------- guided placement kernels ----------------

#[derive(Clone, Debug)]
struct AnchorMatch {
    ligand_index: usize,
    receptor_index: i64,
    receptor_coordinate: Vec3,
    target_coordinate: Vec3,
    requested_distance: f64,
    lane_index: usize,
}

#[derive(Clone, Debug)]
struct LaneSpec<'a> {
    ligand_indices: &'a [i64],
    receptor_indices: &'a [i64],
    receptor_coords: &'a [Vec3],
    distance: f64,
}

fn build_multi_anchor_matches(
    conformer_len: usize,
    pocket_center: Vec3,
    seed: i64,
    proposal_index: i64,
    lanes: &[LaneSpec<'_>],
) -> Result<Vec<AnchorMatch>, String> {
    let mut matches = Vec::new();
    let mut retained: Vec<(usize, i64, f64)> = Vec::new();
    for (lane_index, lane) in lanes.iter().enumerate() {
        let ligand_rows = lane.ligand_indices;
        let receptor_rows = lane.receptor_indices;
        if ligand_rows.is_empty() || receptor_rows.is_empty() {
            continue;
        }
        if ligand_rows.len() != ligand_rows.len()
            || lane.receptor_coords.len() != receptor_rows.len()
        {
            return Err("lane receptor coordinate length mismatch".to_string());
        }
        let flat_count = ligand_rows.len() * receptor_rows.len();
        let domain = format!("multi-anchor-lane-{lane_index}");
        for flat_index in bounded_flat_indices(flat_count, seed, proposal_index, &domain) {
            let ligand_raw = ligand_rows[flat_index / receptor_rows.len()];
            if ligand_raw < 0 || (ligand_raw as usize) >= conformer_len {
                return Err("ligand anchor index out of bounds".to_string());
            }
            let ligand_index = ligand_raw as usize;
            let receptor_pos = flat_index % receptor_rows.len();
            let receptor_index = receptor_rows[receptor_pos];
            let receptor_coordinate = lane.receptor_coords[receptor_pos];
            let identity = (ligand_index, receptor_index, lane.distance);
            if retained.iter().any(|existing| {
                existing.0 == identity.0
                    && existing.1 == identity.1
                    && existing.2 == identity.2
            }) {
                continue;
            }
            retained.push(identity);
            let direction = unit_toward_pocket(
                receptor_coordinate,
                pocket_center,
                seed,
                proposal_index,
            )?;
            let target_coordinate =
                add3(receptor_coordinate, scale3(direction, lane.distance));
            matches.push(AnchorMatch {
                ligand_index,
                receptor_index,
                receptor_coordinate,
                target_coordinate,
                requested_distance: lane.distance,
                lane_index,
            });
        }
    }
    Ok(matches)
}

fn multi_anchor_rotation(
    source: &[Vec3],
    target: &[Vec3],
    base_rotation: &Mat3,
) -> Result<Mat3, String> {
    if source.len() >= 3 {
        let source_mean = mean_rows(source);
        let target_mean = mean_rows(target);
        let source_centered: Vec<Vec3> = source
            .iter()
            .map(|p| sub3(*p, source_mean))
            .collect();
        let target_centered: Vec<Vec3> = target
            .iter()
            .map(|p| sub3(*p, target_mean))
            .collect();
        let covariance = centered_covariance(&source_centered, &target_centered);
        if second_singular_value(&covariance) > MULTI_ANCHOR_ROTATION_SV_THRESHOLD {
            return Ok(horn_column_rotation_from_covariance(&covariance));
        }
    }
    let base_source: Vec<Vec3> = source
        .iter()
        .map(|p| row_apply_transpose(*p, base_rotation))
        .collect();
    let source_vector = sub3(base_source[1], base_source[0]);
    let target_vector = sub3(target[1], target[0]);
    if norm3(source_vector) <= MULTI_ANCHOR_PAIR_NORM_THRESHOLD
        || norm3(target_vector) <= MULTI_ANCHOR_PAIR_NORM_THRESHOLD
    {
        return Err("multi-anchor pair is geometrically degenerate".to_string());
    }
    let between = rotation_between(source_vector, target_vector)?;
    Ok(mat3_mul(&between, base_rotation))
}

#[pyfunction]
#[pyo3(signature = (
    conformer,
    base_rotation,
    pocket_center,
    translation_radius_angstrom,
    seed,
    proposal_index,
    lane_ligand_indices,
    lane_ligand_offsets,
    lane_receptor_indices,
    lane_receptor_coords,
    lane_receptor_offsets,
    lane_distances,
    multi_anchor_min_separation_angstrom,
    multi_anchor_max_distance_mismatch_angstrom,
    multi_anchor_max_points
))]
#[allow(clippy::too_many_arguments)]
fn guided_multi_anchor_transform<'py>(
    py: Python<'py>,
    conformer: PyReadonlyArray2<'py, f64>,
    base_rotation: PyReadonlyArray2<'py, f64>,
    pocket_center: PyReadonlyArray1<'py, f64>,
    translation_radius_angstrom: f64,
    seed: i64,
    proposal_index: i64,
    lane_ligand_indices: PyReadonlyArray1<'py, i64>,
    lane_ligand_offsets: PyReadonlyArray1<'py, i64>,
    lane_receptor_indices: PyReadonlyArray1<'py, i64>,
    lane_receptor_coords: PyReadonlyArray2<'py, f64>,
    lane_receptor_offsets: PyReadonlyArray1<'py, i64>,
    lane_distances: PyReadonlyArray1<'py, f64>,
    multi_anchor_min_separation_angstrom: f64,
    multi_anchor_max_distance_mismatch_angstrom: f64,
    multi_anchor_max_points: i64,
) -> PyResult<(
    &'py PyArray2<f64>,
    &'py PyArray2<f64>,
    &'py PyArray1<f64>,
    Vec<i64>,
    Vec<i64>,
    f64,
    f64,
)> {
    if !translation_radius_angstrom.is_finite()
        || translation_radius_angstrom < 0.0
        || !multi_anchor_min_separation_angstrom.is_finite()
        || multi_anchor_min_separation_angstrom < 0.0
        || !multi_anchor_max_distance_mismatch_angstrom.is_finite()
        || multi_anchor_max_distance_mismatch_angstrom < 0.0
    {
        return Err(invalid("guided multi-anchor policy scalar is invalid"));
    }
    if !(2..=3).contains(&multi_anchor_max_points) {
        return Err(invalid("multi_anchor_max_points must be 2 or 3"));
    }
    let conformer_points = finite_rows3(conformer, "conformer")?;
    let base = matrix3(base_rotation, "base_rotation")?;
    let center = vector3(pocket_center, "pocket_center")?;
    let ligand_all = readonly_i64(lane_ligand_indices, "lane_ligand_indices")?;
    let lig_offsets = readonly_i64(lane_ligand_offsets, "lane_ligand_offsets")?;
    let receptor_all = readonly_i64(lane_receptor_indices, "lane_receptor_indices")?;
    let receptor_coords_all = finite_rows3(lane_receptor_coords, "lane_receptor_coords")?;
    let rec_offsets = readonly_i64(lane_receptor_offsets, "lane_receptor_offsets")?;
    let distances = readonly_f64(lane_distances, "lane_distances")?;
    if lig_offsets.len() != 6 || rec_offsets.len() != 6 || distances.len() != 5 {
        return Err(invalid("guided lane offsets/distances shape mismatch"));
    }
    if lig_offsets[0] != 0
        || rec_offsets[0] != 0
        || *lig_offsets.last().unwrap() != ligand_all.len() as i64
        || *rec_offsets.last().unwrap() != receptor_all.len() as i64
        || receptor_coords_all.len() != receptor_all.len()
    {
        return Err(invalid("guided lane offsets must cover lane arrays"));
    }
    let mut lanes = Vec::with_capacity(5);
    for lane_index in 0..5 {
        let l0 = lig_offsets[lane_index];
        let l1 = lig_offsets[lane_index + 1];
        let r0 = rec_offsets[lane_index];
        let r1 = rec_offsets[lane_index + 1];
        if l0 < 0 || l1 < l0 || l1 > ligand_all.len() as i64
            || r0 < 0 || r1 < r0 || r1 > receptor_all.len() as i64
        {
            return Err(invalid("guided lane offsets are invalid"));
        }
        lanes.push(LaneSpec {
            ligand_indices: &ligand_all[l0 as usize..l1 as usize],
            receptor_indices: &receptor_all[r0 as usize..r1 as usize],
            receptor_coords: &receptor_coords_all[r0 as usize..r1 as usize],
            distance: distances[lane_index],
        });
    }
    let matches = build_multi_anchor_matches(
        conformer_points.len(),
        center,
        seed,
        proposal_index,
        &lanes,
    )
    .map_err(|error| invalid(error))?;
    if matches.len() < 2 {
        return Err(invalid("multi-anchor chemistry is unavailable"));
    }
    let min_separation = multi_anchor_min_separation_angstrom;
    let max_mismatch = multi_anchor_max_distance_mismatch_angstrom;
    let mut pair_candidates: Vec<(f64, i64, usize, usize, i64, i64, usize, usize)> = Vec::new();
    for first_index in 0..matches.len() {
        let first = &matches[first_index];
        for second_index in (first_index + 1)..matches.len() {
            let second = &matches[second_index];
            if first.ligand_index == second.ligand_index
                || first.receptor_index == second.receptor_index
            {
                continue;
            }
            let source_distance = norm3(sub3(
                conformer_points[first.ligand_index],
                conformer_points[second.ligand_index],
            ));
            let target_distance = norm3(sub3(
                first.target_coordinate,
                second.target_coordinate,
            ));
            if source_distance < min_separation || target_distance < min_separation {
                continue;
            }
            let mismatch = (source_distance - target_distance).abs();
            if mismatch > max_mismatch {
                continue;
            }
            let same_lane = if first.lane_index == second.lane_index {
                1i64
            } else {
                0i64
            };
            let ligand_min = first.ligand_index.min(second.ligand_index);
            let ligand_max = first.ligand_index.max(second.ligand_index);
            let receptor_min = first.receptor_index.min(second.receptor_index);
            let receptor_max = first.receptor_index.max(second.receptor_index);
            pair_candidates.push((
                mismatch,
                same_lane,
                ligand_min,
                ligand_max,
                receptor_min,
                receptor_max,
                first_index,
                second_index,
            ));
        }
    }
    if pair_candidates.is_empty() {
        return Err(invalid("multi-anchor geometry is incompatible"));
    }
    pair_candidates.sort_by(|a, b| {
        a.0.partial_cmp(&b.0)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then(a.1.cmp(&b.1))
            .then(a.2.cmp(&b.2))
            .then(a.3.cmp(&b.3))
            .then(a.4.cmp(&b.4))
            .then(a.5.cmp(&b.5))
    });
    let pair_choice_count = pair_candidates.len().min(8);
    let pair_choice = pair_candidates[pick_index(
        pair_choice_count,
        seed,
        proposal_index,
        "multi-anchor-primary-pair",
    )
    .map_err(|error| invalid(error))?];
    let mut selected: Vec<AnchorMatch> = vec![
        matches[pair_choice.6].clone(),
        matches[pair_choice.7].clone(),
    ];
    while selected.len() < multi_anchor_max_points as usize {
        let selected_ligands: std::collections::BTreeSet<usize> =
            selected.iter().map(|row| row.ligand_index).collect();
        let selected_receptors: std::collections::BTreeSet<i64> =
            selected.iter().map(|row| row.receptor_index).collect();
        let selected_lanes: std::collections::BTreeSet<usize> =
            selected.iter().map(|row| row.lane_index).collect();
        let mut candidates: Vec<(f64, i64, usize, i64, usize)> = Vec::new();
        for (row_index, row) in matches.iter().enumerate() {
            if selected_ligands.contains(&row.ligand_index)
                || selected_receptors.contains(&row.receptor_index)
            {
                continue;
            }
            let mut mismatches: Vec<f64> = Vec::with_capacity(selected.len());
            let mut compatible = true;
            for retained in &selected {
                let source_distance = norm3(sub3(
                    conformer_points[row.ligand_index],
                    conformer_points[retained.ligand_index],
                ));
                let target_distance = norm3(sub3(
                    row.target_coordinate,
                    retained.target_coordinate,
                ));
                if source_distance < min_separation || target_distance < min_separation {
                    compatible = false;
                    break;
                }
                mismatches.push((source_distance - target_distance).abs());
            }
            if !compatible {
                continue;
            }
            let mismatch = mismatches
                .iter()
                .copied()
                .fold(f64::NEG_INFINITY, f64::max);
            if mismatch > max_mismatch {
                continue;
            }
            let lane_seen = if selected_lanes.contains(&row.lane_index) {
                1i64
            } else {
                0i64
            };
            candidates.push((
                mismatch,
                lane_seen,
                row.ligand_index,
                row.receptor_index,
                row_index,
            ));
        }
        if candidates.is_empty() {
            break;
        }
        candidates.sort_by(|a, b| {
            a.0.partial_cmp(&b.0)
                .unwrap_or(std::cmp::Ordering::Equal)
                .then(a.1.cmp(&b.1))
                .then(a.2.cmp(&b.2))
                .then(a.3.cmp(&b.3))
        });
        let choice_count = candidates.len().min(4);
        let domain = format!("multi-anchor-choice-{}", selected.len());
        let choice = candidates[pick_index(choice_count, seed, proposal_index, &domain)
            .map_err(|error| invalid(error))?];
        selected.push(matches[choice.4].clone());
    }
    if selected.len() < 2 {
        return Err(invalid("multi-anchor geometry is incompatible"));
    }
    selected.sort_by(|a, b| {
        a.ligand_index
            .cmp(&b.ligand_index)
            .then(a.receptor_index.cmp(&b.receptor_index))
            .then(a.lane_index.cmp(&b.lane_index))
    });
    let ligand_indices: Vec<i64> = selected.iter().map(|row| row.ligand_index as i64).collect();
    let receptor_indices: Vec<i64> = selected.iter().map(|row| row.receptor_index).collect();
    let source: Vec<Vec3> = selected
        .iter()
        .map(|row| conformer_points[row.ligand_index])
        .collect();
    let target: Vec<Vec3> = selected.iter().map(|row| row.target_coordinate).collect();
    let rotation = multi_anchor_rotation(&source, &target, &base)
        .map_err(|error| invalid(error))?;
    if !proper_rotation_valid(&rotation) {
        return Err(invalid("multi-anchor rotation is not proper"));
    }
    let rotated: Vec<Vec3> = conformer_points
        .iter()
        .map(|point| row_apply_transpose(*point, &rotation))
        .collect();
    let target_mean = mean_rows(&target);
    let rotated_selected_mean = mean_rows(
        &ligand_indices
            .iter()
            .map(|index| rotated[*index as usize])
            .collect::<Vec<_>>(),
    );
    let mut translation = sub3(target_mean, rotated_selected_mean);
    let mut coordinates: Vec<Vec3> = rotated
        .iter()
        .map(|point| add3(*point, translation))
        .collect();
    let centroid = mean_rows(&coordinates);
    let centroid_delta = sub3(centroid, center);
    let centroid_distance = norm3(centroid_delta);
    if centroid_distance > translation_radius_angstrom {
        let bounded_centroid = add3(
            center,
            scale3(
                centroid_delta,
                translation_radius_angstrom / centroid_distance,
            ),
        );
        let correction = sub3(bounded_centroid, centroid);
        for point in &mut coordinates {
            *point = add3(*point, correction);
        }
        translation = add3(translation, correction);
    }
    let mut observed_sum = 0.0;
    let mut requested_sum = 0.0;
    for (selected_index, row) in selected.iter().enumerate() {
        let observed = norm3(sub3(
            coordinates[row.ligand_index],
            row.receptor_coordinate,
        ));
        observed_sum += observed;
        requested_sum += row.requested_distance;
        let _ = selected_index;
    }
    let count = selected.len() as f64;
    let coordinates_array = array2_rows(py, &coordinates)?;
    let rotation_rows: Vec<Vec3> = (0..3)
        .map(|i| [rotation[i][0], rotation[i][1], rotation[i][2]])
        .collect();
    let rotation_array = array2_rows(py, &rotation_rows)?;
    let translation_array = array1(py, vec![translation[0], translation[1], translation[2]]);
    Ok((
        coordinates_array,
        rotation_array,
        translation_array,
        ligand_indices,
        receptor_indices,
        requested_sum / count,
        observed_sum / count,
    ))
}

#[pyfunction]
#[pyo3(signature = (
    conformer,
    rotation,
    translation,
    ligand_indices,
    receptor_coords,
    requested_distances
))]
fn guided_anchor_distance_scores<'py>(
    py: Python<'py>,
    conformer: PyReadonlyArray2<'py, f64>,
    rotation: PyReadonlyArray2<'py, f64>,
    translation: PyReadonlyArray1<'py, f64>,
    ligand_indices: PyReadonlyArray1<'py, i64>,
    receptor_coords: PyReadonlyArray2<'py, f64>,
    requested_distances: PyReadonlyArray1<'py, f64>,
) -> PyResult<(&'py PyArray1<f64>, f64, f64, f64)> {
    let points = finite_rows3(conformer, "conformer")?;
    let rotation = matrix3(rotation, "rotation")?;
    let translation = vector3(translation, "translation")?;
    let ligand_indices = readonly_i64(ligand_indices, "ligand_indices")?;
    let receptor_coords = finite_rows3(receptor_coords, "receptor_coords")?;
    let requested = readonly_f64(requested_distances, "requested_distances")?;
    if ligand_indices.len() != receptor_coords.len()
        || ligand_indices.len() != requested.len()
        || ligand_indices.is_empty()
    {
        return Err(invalid("guided anchor distance score lengths mismatch"));
    }
    let mut observed = Vec::with_capacity(ligand_indices.len());
    let mut requested_sum = 0.0;
    let mut observed_sum = 0.0;
    let mut max_abs_error = 0.0f64;
    for (index, receptor_coordinate) in ligand_indices.iter().zip(receptor_coords.iter()) {
        if *index < 0 || (*index as usize) >= points.len() || *index as usize >= points.len() {
            return Err(invalid("ligand anchor index out of bounds"));
        }
        let transformed = add3(
            row_apply_transpose(points[*index as usize], &rotation),
            translation,
        );
        let distance = norm3(sub3(transformed, *receptor_coordinate));
        observed.push(distance);
        requested_sum += requested[observed.len() - 1];
        observed_sum += distance;
        let error = (distance - requested[observed.len() - 1]).abs();
        if error > max_abs_error {
            max_abs_error = error;
        }
    }
    let count = observed.len() as f64;
    Ok((
        array1(py, observed),
        requested_sum / count,
        observed_sum / count,
        max_abs_error,
    ))
}

// ---------------- conformer kernels ----------------

fn centered_heavy_points(
    coordinates: &[Vec3],
    heavy_indices: &[usize],
) -> (Vec<Vec3>, Vec3) {
    let selected: Vec<Vec3> = heavy_indices
        .iter()
        .map(|index| coordinates[*index])
        .collect();
    let center = mean_rows(&selected);
    let centered = selected
        .iter()
        .map(|point| sub3(*point, center))
        .collect();
    (centered, center)
}

fn kabsch_rmsd_centered(left: &[Vec3], right: &[Vec3]) -> f64 {
    if left.is_empty() {
        return f64::NAN;
    }
    let rotation = kabsch_column_rotation(left, right);
    let mut sum_sq = 0.0;
    for (p, q) in left.iter().zip(right.iter()) {
        let aligned = row_apply_transpose(*p, &rotation);
        let diff = sub3(aligned, *q);
        sum_sq += dot3(diff, diff);
    }
    (sum_sq / left.len() as f64).sqrt()
}

fn kabsch_rmsd_rows(
    first: &[Vec3],
    second: &[Vec3],
    heavy_indices: &[usize],
) -> f64 {
    let (left, _) = centered_heavy_points(first, heavy_indices);
    let (right, _) = centered_heavy_points(second, heavy_indices);
    kabsch_rmsd_centered(&left, &right)
}

#[pyfunction]
#[pyo3(signature = (first, second, heavy_indices))]
fn conformer_kabsch_rmsd(
    first: PyReadonlyArray2<'_, f64>,
    second: PyReadonlyArray2<'_, f64>,
    heavy_indices: PyReadonlyArray1<'_, i64>,
) -> PyResult<f64> {
    let first_rows = finite_rows3(first, "first")?;
    let second_rows = finite_rows3(second, "second")?;
    if first_rows.len() != second_rows.len() {
        return Err(invalid("conformer shapes must match"));
    }
    let heavy = readonly_i64(heavy_indices, "heavy_indices")?;
    let heavy = validate_heavy_indices(&heavy, first_rows.len(), "heavy_indices", false)?;
    Ok(kabsch_rmsd_rows(&first_rows, &second_rows, &heavy))
}

#[pyfunction]
#[pyo3(signature = (coordinates, reference, heavy_indices))]
fn conformer_kabsch_align<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    reference: PyReadonlyArray2<'py, f64>,
    heavy_indices: PyReadonlyArray1<'py, i64>,
) -> PyResult<(&'py PyArray2<f64>, &'py PyArray2<f64>, &'py PyArray1<f64>)> {
    let moving = finite_rows3(coordinates, "coordinates")?;
    let target = finite_rows3(reference, "reference")?;
    if moving.len() != target.len() {
        return Err(invalid("conformer shapes must match"));
    }
    let heavy = readonly_i64(heavy_indices, "heavy_indices")?;
    let heavy = validate_heavy_indices(&heavy, moving.len(), "heavy_indices", false)?;
    if heavy.len() < 3 {
        return Err(invalid("alignment requires at least 3 heavy atoms"));
    }
    let (moving_centered, moving_center) = centered_heavy_points(&moving, &heavy);
    let (target_centered, target_center) = centered_heavy_points(&target, &heavy);
    let covariance = centered_covariance(&moving_centered, &target_centered);
    if second_singular_value(&covariance) <= 1.0e-8 {
        return Err(invalid("alignment requires non-collinear heavy atoms"));
    }
    let rotation_col = horn_column_rotation_from_covariance(&covariance);
    let rotation_row = mat3_transpose(&rotation_col);
    let rotated_center = row_apply(moving_center, &rotation_row);
    let translation = sub3(target_center, rotated_center);
    let aligned: Vec<Vec3> = moving
        .iter()
        .map(|point| add3(row_apply(*point, &rotation_row), translation))
        .collect();
    let rotation_rows: Vec<Vec3> = (0..3)
        .map(|i| [rotation_row[i][0], rotation_row[i][1], rotation_row[i][2]])
        .collect();
    Ok((
        array2_rows(py, &aligned)?,
        array2_rows(py, &rotation_rows)?,
        array1(py, vec![translation[0], translation[1], translation[2]]),
    ))
}

fn rmsd_matrix_from_centered(
    centered: &[Vec<Vec3>],
) -> Vec<f64> {
    let count = centered.len();
    let mut matrix = vec![0.0f64; count * count];
    if count == 0 {
        return matrix;
    }
    let rows: Vec<Vec<f64>> = (0..count)
        .into_par_iter()
        .map(|i| {
            let mut row = vec![0.0f64; count];
            for j in 0..i {
                row[j] = kabsch_rmsd_centered(&centered[i], &centered[j]);
            }
            row
        })
        .collect();
    for i in 0..count {
        for j in 0..i {
            let value = rows[i][j];
            matrix[i * count + j] = value;
            matrix[j * count + i] = value;
        }
        matrix[i * count + i] = 0.0;
    }
    matrix
}

fn centered_conformers(
    conformers: &[Vec<Vec3>],
    heavy: &[usize],
) -> Vec<Vec<Vec3>> {
    conformers
        .iter()
        .map(|conf| centered_heavy_points(conf, heavy).0)
        .collect()
}

#[pyfunction]
#[pyo3(signature = (coordinates, heavy_indices))]
fn conformer_rmsd_matrix<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    heavy_indices: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyArray2<f64>> {
    let shape = coordinates.shape().to_vec();
    let conformers = conformers3d(coordinates, "coordinates")?;
    let atom_count = if shape.len() == 3 { shape[1] } else { 0 };
    let heavy = readonly_i64(heavy_indices, "heavy_indices")?;
    let heavy = validate_heavy_indices(&heavy, atom_count, "heavy_indices", false)?;
    let centered = centered_conformers(&conformers, &heavy);
    let matrix = rmsd_matrix_from_centered(&centered);
    array2_square(py, matrix, conformers.len())
}

#[pyfunction]
#[pyo3(signature = (coordinates, heavy_indices, threshold, selected_count))]
fn conformer_pairwise_rmsd_and_select<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    heavy_indices: PyReadonlyArray1<'py, i64>,
    threshold: f64,
    selected_count: i64,
) -> PyResult<(&'py PyArray2<f64>, &'py PyArray1<i64>, &'py PyArray1<f64>)> {
    if !threshold.is_finite() || threshold < 0.0 || selected_count < 0 {
        return Err(invalid("conformer diversity selection parameters invalid"));
    }
    let shape = coordinates.shape().to_vec();
    let conformers = conformers3d(coordinates, "coordinates")?;
    let atom_count = if shape.len() == 3 { shape[1] } else { 0 };
    let heavy = readonly_i64(heavy_indices, "heavy_indices")?;
    let heavy = validate_heavy_indices(&heavy, atom_count, "heavy_indices", false)?;
    let centered = centered_conformers(&conformers, &heavy);
    let count = centered.len();
    let matrix = rmsd_matrix_from_centered(&centered);
    let mut selected: Vec<usize> = Vec::new();
    let mut minimums: Vec<f64> = Vec::new();
    for candidate in 0..count {
        if selected.is_empty() {
            selected.push(candidate);
            minimums.push(f64::NAN);
        } else {
            let mut minimum = f64::INFINITY;
            for &retained in &selected {
                let value = matrix[candidate * count + retained];
                if value < minimum {
                    minimum = value;
                }
            }
            if !(minimum + DIVERSITY_EPSILON < threshold) {
                selected.push(candidate);
                minimums.push(minimum);
            } else {
                continue;
            }
        }
        if selected.len() as i64 >= selected_count {
            break;
        }
    }
    let matrix_array = array2_square(py, matrix, count)?;
    let selected_array = PyArray1::from_vec(
        py,
        selected.iter().map(|value| *value as i64).collect(),
    );
    let minimum_array = array1(py, minimums);
    Ok((matrix_array, selected_array, minimum_array))
}

#[pyfunction]
#[pyo3(signature = (coordinates, atom_indices, vdw_radii, excluded_pairs, overlap_scale))]
fn conformer_internal_clash_filter<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    atom_indices: PyReadonlyArray1<'py, i64>,
    vdw_radii: PyReadonlyArray1<'py, f64>,
    excluded_pairs: PyReadonlyArray2<'py, i64>,
    overlap_scale: f64,
) -> PyResult<(&'py PyArray1<u8>, &'py PyArray1<f64>, &'py PyArray1<i64>)> {
    if !overlap_scale.is_finite() || overlap_scale <= 0.0 {
        return Err(invalid("overlap_scale must be positive and finite"));
    }
    let shape = coordinates.shape().to_vec();
    let conformers = conformers3d(coordinates, "coordinates")?;
    let atom_count = if shape.len() == 3 { shape[1] } else { 0 };
    let atom_indices_raw = readonly_i64(atom_indices, "atom_indices")?;
    let radii = readonly_f64(vdw_radii, "vdw_radii")?;
    if atom_indices_raw.len() != radii.len() {
        return Err(invalid("atom_indices and vdw_radii lengths mismatch"));
    }
    let atom_indices = validate_heavy_indices(
        &atom_indices_raw,
        atom_count,
        "atom_indices",
        false,
    )?;
    if radii.iter().any(|value| *value <= 0.0) {
        return Err(invalid("vdw_radii must be positive"));
    }
    let pair_view = excluded_pairs.as_array();
    if pair_view.ncols() != 2 {
        return Err(invalid("excluded_pairs must have shape [P,2]"));
    }
    let mut excluded: Vec<(usize, usize)> = Vec::with_capacity(pair_view.nrows());
    for row in pair_view.outer_iter() {
        let a = row[0];
        let b = row[1];
        if a < 0 || b < 0 || a as usize >= atom_indices.len() || b as usize >= atom_indices.len()
        {
            return Err(invalid("excluded pair index out of bounds"));
        }
        excluded.push((a as usize, b as usize));
    }
    let is_excluded = |i: usize, j: usize| -> bool {
        excluded
            .iter()
            .any(|(a, b)| (*a == i && *b == j) || (*a == j && *b == i))
    };
    let results: Vec<(u8, f64, i64)> = conformers
        .par_iter()
        .map(|conformer| {
            let mut minimum_ratio = f64::INFINITY;
            let mut clash_count = 0i64;
            for i in 0..atom_indices.len() {
                for j in (i + 1)..atom_indices.len() {
                    if is_excluded(i, j) {
                        continue;
                    }
                    let distance = norm3(sub3(
                        conformer[atom_indices[i]],
                        conformer[atom_indices[j]],
                    ));
                    let denominator = radii[i] + radii[j];
                    let ratio = distance / denominator;
                    if ratio < minimum_ratio {
                        minimum_ratio = ratio;
                    }
                    if ratio < overlap_scale {
                        clash_count += 1;
                    }
                }
            }
            let safe = minimum_ratio >= overlap_scale;
            (if safe { 1u8 } else { 0u8 }, minimum_ratio, clash_count)
        })
        .collect();
    let mut safe_values = Vec::with_capacity(results.len());
    let mut ratio_values = Vec::with_capacity(results.len());
    let mut clash_values = Vec::with_capacity(results.len());
    for (safe, ratio, count) in results {
        safe_values.push(safe);
        ratio_values.push(ratio);
        clash_values.push(count);
    }
    Ok((
        PyArray1::from_vec(py, safe_values),
        array1(py, ratio_values),
        PyArray1::from_vec(py, clash_values),
    ))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(guided_multi_anchor_transform, module)?)?;
    module.add_function(wrap_pyfunction!(guided_anchor_distance_scores, module)?)?;
    module.add_function(wrap_pyfunction!(conformer_kabsch_rmsd, module)?)?;
    module.add_function(wrap_pyfunction!(conformer_kabsch_align, module)?)?;
    module.add_function(wrap_pyfunction!(conformer_rmsd_matrix, module)?)?;
    module.add_function(wrap_pyfunction!(
        conformer_pairwise_rmsd_and_select,
        module
    )?)?;
    module.add_function(wrap_pyfunction!(conformer_internal_clash_filter, module)?)?;
    module.add(
        "GUIDED_CONFORMER_KERNELS_ID",
        GUIDED_CONFORMER_KERNELS_ID,
    )?;
    Ok(())
}
