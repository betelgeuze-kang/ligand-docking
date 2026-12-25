//! Wave 10B follow-up: exact Rust parity for R4-PoseVS NumPy reference.
//!
//! Python-facing signature: ``score_r4_pose_vs_batch(weights, poses) -> list[dict]``
//! * weights: parsed payload dict or path to JSON file (parsed via Python json).
//! * poses: sequence of mappings with ``pose_features`` (35) and ``vs_features`` (35)
//!   matching the authoritative ``betelgeuze.rescorer_r4_pose_vs/1.0.0`` schema.
//! * outputs exactly: pose_score, predicted_pKd, vs_rank_score, confidence_tier,
//!   applicability_warning. Formatting of warning strings uses Python ``format``
//!   so ``%g``/``:.4f``/``:g`` text matches the w1 runtime bit-for-bit.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

pub const R4_SCHEMA_ID: &str = "betelgeuze.rescorer_r4_pose_vs/1.0.0";
pub const R4_VERSION: &str = "1.0.0";

const EXPECTED_FEATURES: [&str; 35] = [
    "pair_rbf_00", "pair_rbf_01", "pair_rbf_02", "pair_rbf_03", "pair_rbf_04",
    "pair_rbf_05", "pair_rbf_06", "pair_rbf_07", "pair_rbf_08", "pair_rbf_09",
    "pair_rbf_10", "pair_rbf_11", "pair_rbf_12", "pair_rbf_13", "pair_rbf_14",
    "pair_rbf_15", "clash_min_distance_ratio", "surface_min", "surface_mean",
    "elec_clipped_per_heavy", "dir_cos_mean_0", "dir_cos_mean_1", "dir_cos_mean_2",
    "dir_cos_mean_3", "dir_cos_mean_4", "pair_count_per_heavy", "lig_heavy_atoms",
    "lig_rotatable_bonds", "fragment_le15", "high_rotor_ge8",
    "lig_hydrophobic_aromatic_pair_fraction", "rec_hydrophobic_aromatic_pair_fraction",
    "dir_abs_per_heavy", "anchor_base_score", "baseline_r35_delta",
];

#[derive(Clone, Debug)]
struct Member {
    feature_mean: Vec<f64>,
    feature_std: Vec<f64>,
    w1: Vec<Vec<f64>>,
    b1: Vec<f64>,
    w2: Vec<Vec<f64>>,
    b2: Vec<f64>,
    w3: Vec<Vec<f64>>,
    b3: Vec<f64>,
    linear_w: Vec<f64>,
    linear_b: f64,
    pkd_scale: f64,
    pkd_bias: f64,
}

fn get_f64(obj: &PyAny, key: &str) -> PyResult<f64> {
    obj.get_item(key)
        .map_err(|_| PyValueError::new_err(format!("R4 missing field '{key}'")))?
        .extract::<f64>()
}
fn get_vec(obj: &PyAny, key: &str) -> PyResult<Vec<f64>> {
    obj.get_item(key)
        .map_err(|_| PyValueError::new_err(format!("R4 missing field '{key}'")))?
        .extract::<Vec<f64>>()
        .map_err(|_| PyValueError::new_err(format!("R4 field '{key}' must be float sequence")))
}
fn get_mat(obj: &PyAny, key: &str) -> PyResult<Vec<Vec<f64>>> {
    obj.get_item(key)
        .map_err(|_| PyValueError::new_err(format!("R4 missing field '{key}'")))?
        .extract::<Vec<Vec<f64>>>()
        .map_err(|_| PyValueError::new_err(format!("R4 field '{key}' must be 2D float matrix")))
}

fn parse_members(head: &PyAny, require_pkd: bool) -> PyResult<Vec<Member>> {
    let members_obj = head.get_item("members")
        .map_err(|_| PyValueError::new_err("R4 head missing 'members'"))?;
    let seq: Vec<&PyAny> = members_obj.extract()
        .map_err(|_| PyValueError::new_err("R4 head 'members' must be sequence"))?;
    let mut out = Vec::with_capacity(seq.len());
    for m in seq {
        let mlp = m.get_item("mlp").map_err(|_| PyValueError::new_err("R4 member missing mlp"))?;
        let feature_mean = get_vec(m, "feature_mean")?;
        let feature_std_raw = get_vec(m, "feature_std")?;
        let feature_std = feature_std_raw.into_iter().map(|v| v.max(1.0e-6)).collect::<Vec<f64>>();
        let w1 = get_mat(mlp, "w1")?;
        let b1 = get_vec(mlp, "b1")?;
        let w2 = get_mat(mlp, "w2")?;
        let b2 = get_vec(mlp, "b2")?;
        let w3 = get_mat(mlp, "w3")?;
        let b3 = get_vec(mlp, "b3")?;
        let linear_w = get_vec(m, "linear_w")?;
        let linear_b = get_f64(m, "linear_b")?;
        let (pkd_scale, pkd_bias) = if require_pkd {
            let ps = get_f64(m, "pkd_scale")?;
            let pb = get_f64(m, "pkd_bias")?;
            if !ps.is_finite() || !pb.is_finite() {
                return Err(PyValueError::new_err("non-finite vs member pkd_scale/pkd_bias"));
            }
            (ps, pb)
        } else { (1.0, 0.0) };
        let n_in = feature_mean.len();
        if n_in != 35 || feature_std.len() != n_in || linear_w.len() != n_in {
            return Err(PyValueError::new_err("R4 member feature/linear length mismatch"));
        }
        if w1.is_empty() || w1.len() != n_in || w1[0].is_empty() || b1.len() != w1[0].len() {
            return Err(PyValueError::new_err("R4 w1/b1 shape mismatch"));
        }
        let h1 = w1[0].len();
        if w2.is_empty() || w2.len() != h1 || w2[0].is_empty() || b2.len() != w2[0].len() {
            return Err(PyValueError::new_err("R4 w2/b2 shape mismatch"));
        }
        let h2 = w2[0].len();
        if w3.len() != h2 || w3[0].len() != 1 || b3.len() != 1 {
            return Err(PyValueError::new_err("R4 w3/b3 shape mismatch"));
        }
        out.push(Member { feature_mean, feature_std, w1, b1, w2, b2, w3, b3, linear_w, linear_b, pkd_scale, pkd_bias });
    }
    Ok(out)
}

fn member_forward(m: &Member, x: &[f64]) -> f64 {
    let n_in = m.feature_mean.len();
    let mut z = [0.0f64; 35];
    for i in 0..n_in {
        z[i] = (x[i] - m.feature_mean[i]) / m.feature_std[i];
    }
    let h1n = m.b1.len();
    let mut a1 = vec![0.0f64; h1n];
    for j in 0..h1n {
        let mut s = m.b1[j];
        for i in 0..n_in { s += z[i] * m.w1[i][j]; }
        a1[j] = s.tanh();
    }
    let h2n = m.b2.len();
    let mut a2 = vec![0.0f64; h2n];
    for j in 0..h2n {
        let mut s = m.b2[j];
        for i in 0..h1n { s += a1[i] * m.w2[i][j]; }
        a2[j] = s.tanh();
    }
    let mut out = m.b3[0];
    for i in 0..h2n { out += a2[i] * m.w3[i][0]; }
    let mut lin = m.linear_b;
    for i in 0..n_in { lin += z[i] * m.linear_w[i]; }
    out + lin
}

fn mean_and_pstd(vals: &[f64]) -> (f64, f64) {
    let n = vals.len() as f64;
    let mean = vals.iter().sum::<f64>() / n;
    let var = vals.iter().map(|v| (v - mean) * (v - mean)).sum::<f64>() / n;
    (mean, var.sqrt())
}

#[inline]
fn parse_feature_vec(obj: &PyAny, key: &str, pi: usize) -> PyResult<Vec<f64>> {
    obj.get_item(key)
        .or_else(|_| obj.get_item("features"))
        .map_err(|_| PyValueError::new_err(format!("R4 pose {pi} missing '{key}'")))?
        .extract::<Vec<f64>>()
        .map_err(|_| PyValueError::new_err(format!("R4 pose {pi} '{key}' must be 35 floats")))
        .and_then(|v| if v.len() == 35 { Ok(v) } else { Err(PyValueError::new_err(format!("R4 pose {pi} '{key}' must have 35 features"))) })
}

fn py_fmt(py: Python<'_>, value: f64, spec: &str) -> PyResult<String> {
    let obj = value.into_py(py);
    obj.as_ref(py).call_method1("__format__", (spec,))?.extract::<String>()
}

#[pyfunction]
fn score_r4_pose_vs_batch<'py>(
    py: Python<'py>,
    weights: &PyAny,
    poses: &PyAny,
) -> PyResult<&'py PyList> {
    let weight_holder: PyObject;
    let weight_obj: &PyAny = if let Ok(path) = weights.extract::<String>() {
        let text = std::fs::read_to_string(&path)
            .map_err(|e| PyValueError::new_err(format!("R4 weights path read failed: {e}")))?;
        let json_mod = py.import("json")?;
        weight_holder = json_mod.call_method1("loads", (text,))?.into_py(py);
        weight_holder.as_ref(py)
    } else {
        weights
    };
    let schema = weight_obj.get_item("schema_id").ok().and_then(|v| v.extract::<String>().ok()).unwrap_or_default();
    if schema != R4_SCHEMA_ID {
        return Err(PyValueError::new_err(format!("unexpected schema_id: {schema:?}")));
    }
    let version = weight_obj.get_item("version").ok().and_then(|v| v.extract::<String>().ok()).unwrap_or_default();
    if version != R4_VERSION {
        return Err(PyValueError::new_err(format!("unexpected version: {version:?}")));
    }
    let features_obj = weight_obj.get_item("feature_names")
        .map_err(|_| PyValueError::new_err("R4 weights missing feature_names"))?;
    let features: Vec<String> = features_obj.extract()
        .map_err(|_| PyValueError::new_err("feature_names must be string sequence"))?;
    if features.len() != 35 || features.iter().zip(EXPECTED_FEATURES.iter()).any(|(a, b)| a != b) {
        return Err(PyValueError::new_err("feature_names do not match frozen R4 feature contract"));
    }
    let anchor_index = 33usize;
    let clash_index = 16usize;
    let heavy_index = 26usize;
    let rotor_index = 27usize;
    let pair_obj = weight_obj.get_item("pair_channels")
        .map_err(|_| PyValueError::new_err("R4 weights missing pair_channels"))?;
    if pair_obj.get_item("n_channels").ok().and_then(|v| v.extract::<i64>().ok()) != Some(16) {
        return Err(PyValueError::new_err("pair_channels.n_channels must be 16"));
    }
    let guard_obj = weight_obj.get_item("clash_guard")
        .map_err(|_| PyValueError::new_err("R4 weights missing clash_guard"))?;
    let clash_low = get_f64(guard_obj, "ratio_low")?;
    let clash_high = get_f64(guard_obj, "ratio_high")?;
    let wall_weight = get_f64(guard_obj, "wall_weight")?;
    let pose_head = weight_obj.get_item("pose_head")
        .map_err(|_| PyValueError::new_err("R4 weights missing pose_head"))?;
    let anchor = pose_head.get_item("anchor").ok().and_then(|v| v.extract::<String>().ok()).unwrap_or_else(|| "b0".to_owned());
    if anchor != "b0" {
        return Err(PyValueError::new_err("pose_head.anchor must be 'b0'"));
    }
    let alpha_max = get_f64(pose_head, "alpha_max")?;
    let pose_members = parse_members(pose_head, false)?;
    if pose_members.len() < 3 {
        return Err(PyValueError::new_err("pose_head requires >=3 ensemble members"));
    }
    let vs_head = weight_obj.get_item("vs_affinity_head")
        .map_err(|_| PyValueError::new_err("R4 weights missing vs_affinity_head"))?;
    let vs_members = parse_members(vs_head, true)?;
    if vs_members.len() < 3 {
        return Err(PyValueError::new_err("vs_affinity_head requires >=3 ensemble members"));
    }
    let conf_obj = vs_head.get_item("confidence_thresholds")
        .or_else(|_| weight_obj.get_item("confidence_thresholds"))
        .ok();
    let high_max_std = conf_obj.as_ref().and_then(|o| o.get_item("high_max_std").ok()).and_then(|v| v.extract::<f64>().ok()).unwrap_or(0.5);
    let medium_max_std = conf_obj.as_ref().and_then(|o| o.get_item("medium_max_std").ok()).and_then(|v| v.extract::<f64>().ok()).unwrap_or(1.2);

    let pose_seq: Vec<&PyAny> = poses.extract()
        .map_err(|_| PyValueError::new_err("R4 poses must be a sequence of mappings"))?;
    let out = PyList::empty(py);
    for (pi, pose) in pose_seq.iter().enumerate() {
        let pf = parse_feature_vec(pose, "pose_features", pi)?;
        let vf = parse_feature_vec(pose, "vs_features", pi)?;
        let pose_vals: Vec<f64> = pose_members.iter().map(|m| member_forward(m, &pf)).collect();
        let (raw_mean, pose_std) = mean_and_pstd(&pose_vals);
        let denom = alpha_max.max(1.0e-12);
        let bounded = alpha_max * (raw_mean / denom).tanh();
        let anchor_val = pf[anchor_index];
        let ratio_pose = pf[clash_index];
        let mut wall = 0.0f64;
        if ratio_pose.is_finite() && ratio_pose < clash_high {
            let frac = ((clash_high - ratio_pose) / (clash_high - clash_low).max(1.0e-12)).clamp(0.0, 1.0);
            wall = wall_weight * frac;
        }
        let pose_score = anchor_val + bounded + wall;
        let vs_member_pkd: Vec<f64> = vs_members.iter().map(|m| m.pkd_scale * member_forward(m, &vf) + m.pkd_bias).collect();
        let (predicted_pkd, vs_std) = mean_and_pstd(&vs_member_pkd);
        let disagreement = vs_std.max(pose_std);
        let tier = if disagreement <= high_max_std { "high" } else if disagreement <= medium_max_std { "medium" } else { "low" };
        let heavy = vf[heavy_index];
        let rotors = vf[rotor_index];
        let ratio = vf[clash_index];
        let mut reasons: Vec<String> = Vec::new();
        if heavy < 8.0 || heavy > 80.0 {
            reasons.push(format!("extreme_heavy_atoms={}", py_fmt(py, heavy, "g")?));
        }
        if rotors > 30.0 {
            reasons.push(format!("extreme_rotatable_bonds={}", py_fmt(py, rotors, "g")?));
        }
        if ratio < clash_high {
            reasons.push(format!("clash_min_ratio={}<{}", py_fmt(py, ratio, ".4f")?, py_fmt(py, clash_high, "g")?));
        }
        if disagreement > medium_max_std {
            reasons.push(format!("ensemble_std={}>{}", py_fmt(py, disagreement, ".4f")?, py_fmt(py, medium_max_std, "g")?));
        }
        if vf.iter().any(|v| !v.is_finite()) || pf.iter().any(|v| !v.is_finite()) {
            reasons.push("non_finite_feature".to_owned());
        }
        let warning = if reasons.is_empty() { None } else { Some(format!("out_of_domain:{}", reasons.join(","))) };
        let d = PyDict::new(py);
        d.set_item("pose_score", pose_score)?;
        d.set_item("predicted_pKd", predicted_pkd)?;
        d.set_item("vs_rank_score", -predicted_pkd)?;
        d.set_item("confidence_tier", tier)?;
        d.set_item("applicability_warning", warning)?;
        out.append(d)?;
    }
    Ok(out)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(score_r4_pose_vs_batch, module)?)?;
    Ok(())
}
