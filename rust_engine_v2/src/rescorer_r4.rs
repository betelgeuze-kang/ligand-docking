//! Wave 10B R4-PoseVS native Rust inference kernel (Zero-Torch).
//!
//! Python-facing API:
//!   ``score_r4_pose_vs_batch(weights, poses) -> list[dict]``
//! * ``weights``: parsed weight mapping or path to JSON file (parsed with Python json;
//!   no new Cargo dependency). Must contain ``schema_id ==
//!   "betelgeuze.rescorer_r4_pose_vs/1.0.0"``.
//! * ``poses``: sequence of mappings. Each pose supplies ``pose_features`` (and/or
//!   ``vs_features``) sequence of floats; optional ``b0`` baseline score,
//!   ``clash_ratio`` (ligand-receptor vdw-normalized min-distance ratio),
//!   ``heavy_atom_count``/``ha``, ``rotor_count``/``rotors``.
//! * Returns one dict per pose with EXACTLY keys: ``pose_score`` (lower better,
//!   B0 + capped residual + clash wall), ``predicted_pKd`` (uncalibrated mean VS head),
//!   ``vs_rank_score`` (= -predicted_pKd, lower better), ``confidence_tier``
//!   ("high"|"medium"|"low" from ensemble std thresholds), and
//!   ``applicability_warning`` (string or None).
//! MLP activation is tanh; matrices are row-major JSON lists; deterministic f64.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

pub const R4_SCHEMA_ID: &str = "betelgeuze.rescorer_r4_pose_vs/1.0.0";

#[derive(Clone, Debug)]
struct Member {
    w1: Vec<Vec<f64>>,
    b1: Vec<f64>,
    w2: Vec<Vec<f64>>,
    b2: Vec<f64>,
    w3: Vec<Vec<f64>>,
    b3: Vec<f64>,
    linear_w: Vec<f64>,
    linear_b: f64,
    feature_mean: Vec<f64>,
    feature_std: Vec<f64>,
    pkd_scale: f64,
    pkd_bias: f64,
}

fn extract_vec_f64(obj: &PyAny, name: &str) -> PyResult<Vec<f64>> {
    obj.extract::<Vec<f64>>()
        .map_err(|_| PyValueError::new_err(format!("R4 weights/poses field '{name}' must be a sequence of floats")))
}

fn extract_mat(obj: &PyAny, name: &str) -> PyResult<Vec<Vec<f64>>> {
    obj.extract::<Vec<Vec<f64>>>()
        .map_err(|_| PyValueError::new_err(format!("R4 weights field '{name}' must be a 2D float matrix")))
}

fn parse_members(head: &PyAny, need_vs: bool) -> PyResult<(Vec<Member>, f64)> {
    let members_obj = head.get_item("members").map_err(|_| {
        PyValueError::new_err("R4 head missing 'members'")
    })?;
    let members_seq: Vec<&PyAny> = members_obj.extract().map_err(|_| {
        PyValueError::new_err("R4 head 'members' must be a sequence")
    })?;
    let mut out = Vec::with_capacity(members_seq.len());
    for m in members_seq {
        let mlp = m.get_item("mlp").map_err(|_| PyValueError::new_err("R4 member missing mlp"))?;
        let w1 = extract_mat(mlp.get_item("w1").map_err(|_| PyValueError::new_err("R4 mlp missing w1"))?, "w1")?;
        let b1 = extract_vec_f64(mlp.get_item("b1").map_err(|_| PyValueError::new_err("R4 mlp missing b1"))?, "b1")?;
        let w2 = extract_mat(mlp.get_item("w2").map_err(|_| PyValueError::new_err("R4 mlp missing w2"))?, "w2")?;
        let b2 = extract_vec_f64(mlp.get_item("b2").map_err(|_| PyValueError::new_err("R4 mlp missing b2"))?, "b2")?;
        let w3 = extract_mat(mlp.get_item("w3").map_err(|_| PyValueError::new_err("R4 mlp missing w3"))?, "w3")?;
        let b3 = extract_vec_f64(mlp.get_item("b3").map_err(|_| PyValueError::new_err("R4 mlp missing b3"))?, "b3")?;
        let linear_w = extract_vec_f64(m.get_item("linear_w").map_err(|_| PyValueError::new_err("R4 member missing linear_w"))?, "linear_w")?;
        let linear_b = m.get_item("linear_b").map_err(|_| PyValueError::new_err("R4 member missing linear_b"))?.extract::<f64>()?;
        let feature_mean = extract_vec_f64(m.get_item("feature_mean").map_err(|_| PyValueError::new_err("R4 member missing feature_mean"))?, "feature_mean")?;
        let feature_std = extract_vec_f64(m.get_item("feature_std").map_err(|_| PyValueError::new_err("R4 member missing feature_std"))?, "feature_std")?;
        let pkd_scale = if need_vs {
            m.get_item("pkd_scale").map_err(|_| PyValueError::new_err("R4 VS member missing pkd_scale"))?.extract::<f64>()?
        } else { 1.0 };
        let pkd_bias = if need_vs {
            m.get_item("pkd_bias").map_err(|_| PyValueError::new_err("R4 VS member missing pkd_bias"))?.extract::<f64>()?
        } else { 0.0 };
        let n_in = feature_mean.len();
        if feature_std.len() != n_in || linear_w.len() != n_in {
            return Err(PyValueError::new_err("R4 member feature/linear length mismatch"));
        }
        if w1.is_empty() || w1.len() != n_in || w1[0].is_empty() { return Err(PyValueError::new_err("R4 w1 shape mismatch")); }
        let h1 = w1[0].len();
        if b1.len() != h1 { return Err(PyValueError::new_err("R4 b1 shape mismatch")); }
        if w2.len() != h1 || w2[0].is_empty() { return Err(PyValueError::new_err("R4 w2 shape mismatch")); }
        let h2 = w2[0].len();
        if b2.len() != h2 { return Err(PyValueError::new_err("R4 b2 shape mismatch")); }
        if w3.len() != h2 || w3[0].len() != 1 { return Err(PyValueError::new_err("R4 w3 shape mismatch")); }
        if b3.len() != 1 { return Err(PyValueError::new_err("R4 b3 shape mismatch")); }
        out.push(Member { w1, b1, w2, b2, w3, b3, linear_w, linear_b, feature_mean, feature_std, pkd_scale, pkd_bias });
    }
    if out.is_empty() { return Err(PyValueError::new_err("R4 head members must be non-empty")); }
    let b0 = head.get_item("b0").ok().and_then(|v| v.extract::<f64>().ok()).unwrap_or(0.0);
    Ok((out, b0))
}

fn mlp_linear(member: &Member, feats: &[f64], n_in: usize) -> PyResult<f64> {
    if feats.len() != n_in { return Err(PyValueError::new_err("R4 pose feature length mismatch")); }
    let mut z = vec![0.0f64; n_in];
    let mut lin = member.linear_b;
    for i in 0..n_in {
        let denom = if member.feature_std[i].abs() > 1.0e-12 { member.feature_std[i] } else { 1.0 };
        let v = (feats[i] - member.feature_mean[i]) / denom;
        z[i] = v;
        lin += member.linear_w[i] * v;
    }
    let h1 = member.b1.len();
    let mut a1 = vec![0.0f64; h1];
    for j in 0..h1 {
        let mut s = member.b1[j];
        for i in 0..n_in { s += member.w1[i][j] * z[i]; }
        a1[j] = s.tanh();
    }
    let h2 = member.b2.len();
    let mut a2 = vec![0.0f64; h2];
    for j in 0..h2 {
        let mut s = member.b2[j];
        for i in 0..h1 { s += member.w2[i][j] * a1[i]; }
        a2[j] = s.tanh();
    }
    let mut out = member.b3[0];
    for i in 0..h2 { out += member.w3[i][0] * a2[i]; }
    Ok(lin + out)
}

#[pyfunction]
fn score_r4_pose_vs_batch<'py>(
    py: Python<'py>,
    weights: &PyAny,
    poses: &PyAny,
) -> PyResult<&'py PyList> {
    // Accept parsed dict or JSON path string (parse via Python json; Zero-Torch).
    let weight_obj: &PyAny = if let Ok(path) = weights.extract::<String>() {
        let text = std::fs::read_to_string(&path)
            .map_err(|e| PyValueError::new_err(format!("R4 weights path read failed: {e}")))?;
        let json_mod = py.import("json")?;
        json_mod.call_method1("loads", (text,))?
    } else {
        weights
    };
    let schema = weight_obj.get_item("schema_id").ok().and_then(|v| v.extract::<String>().ok()).unwrap_or_default();
    if schema != R4_SCHEMA_ID {
        return Err(PyValueError::new_err(format!(
            "R4 schema_id mismatch: got '{schema}', expected '{R4_SCHEMA_ID}'"
        )));
    }
    let _ = weight_obj.get_item("feature_names");
    let pair_obj = weight_obj.get_item("pair_channels").map_err(|_| PyValueError::new_err("R4 weights missing pair_channels"))?;
    let _ = pair_obj;
    let guard_obj = weight_obj.get_item("clash_guard").map_err(|_| PyValueError::new_err("R4 weights missing clash_guard"))?;
    let ratio_low = guard_obj.get_item("ratio_low").map_err(|_| PyValueError::new_err("R4 clash_guard missing ratio_low"))?.extract::<f64>()?;
    let ratio_high = guard_obj.get_item("ratio_high").map_err(|_| PyValueError::new_err("R4 clash_guard missing ratio_high"))?.extract::<f64>()?;
    let wall_weight = guard_obj.get_item("wall_weight").map_err(|_| PyValueError::new_err("R4 clash_guard missing wall_weight"))?.extract::<f64>()?;
    if !(ratio_low > 0.0 && ratio_high > ratio_low) { return Err(PyValueError::new_err("R4 clash_guard requires 0 < ratio_low < ratio_high")); }
    let pose_head = weight_obj.get_item("pose_head").map_err(|_| PyValueError::new_err("R4 weights missing pose_head"))?;
    let anchor = pose_head.get_item("anchor").ok().and_then(|v| v.extract::<String>().ok()).unwrap_or_else(|| "b0".to_owned());
    if anchor != "b0" { return Err(PyValueError::new_err("R4 pose_head anchor must be 'b0'")); }
    let alpha_max = pose_head.get_item("alpha_max").ok().and_then(|v| v.extract::<f64>().ok()).unwrap_or(3.0);
    let (pose_members, head_b0) = parse_members(pose_head, false)?;
    let vs_head = weight_obj.get_item("vs_affinity_head").map_err(|_| PyValueError::new_err("R4 weights missing vs_affinity_head"))?;
    let (vs_members, _) = parse_members(vs_head, true)?;
    let conf_obj = vs_head.get_item("confidence_thresholds").map_err(|_| PyValueError::new_err("R4 vs_affinity_head missing confidence_thresholds"))?;
    let high_max_std = conf_obj.get_item("high_max_std").ok().and_then(|v| v.extract::<f64>().ok()).unwrap_or(0.5);
    let medium_max_std = conf_obj.get_item("medium_max_std").ok().and_then(|v| v.extract::<f64>().ok()).unwrap_or(1.2);
    let pose_seq: Vec<&PyAny> = poses.extract().map_err(|_| PyValueError::new_err("R4 poses must be a sequence of mappings"))?;
    let out = PyList::empty(py);
    for (pi, pose) in pose_seq.iter().enumerate() {
        let pfeat_obj = pose.get_item("pose_features").or_else(|_| pose.get_item("features"))
            .map_err(|_| PyValueError::new_err(format!("R4 pose {pi} missing pose_features")))?;
        let pfeats = extract_vec_f64(pfeat_obj, "pose_features")?;
        let vfeat_obj = pose.get_item("vs_features").or_else(|_| pose.get_item("features"))
            .map_err(|_| PyValueError::new_err(format!("R4 pose {pi} missing vs_features")))?;
        let vfeats = extract_vec_f64(vfeat_obj, "vs_features")?;
        let b0 = pose.get_item("b0").ok().and_then(|v| v.extract::<f64>().ok()).unwrap_or(head_b0);
        let clash_ratio = pose.get_item("clash_ratio").ok().and_then(|v| v.extract::<f64>().ok());
        let ha = pose.get_item("heavy_atom_count").ok().and_then(|v| v.extract::<f64>().ok())
            .or_else(|| pose.get_item("ha").ok().and_then(|v| v.extract::<f64>().ok()));
        let rotors = pose.get_item("rotor_count").ok().and_then(|v| v.extract::<f64>().ok())
            .or_else(|| pose.get_item("rotors").ok().and_then(|v| v.extract::<f64>().ok()));
        // Pose head ensemble residual (capped per member, averaged)
        let mut pose_vals = Vec::with_capacity(pose_members.len());
        for m in &pose_members {
            let n_in = m.feature_mean.len();
            let raw = mlp_linear(m, &pfeats, n_in)?;
            let capped = if alpha_max > 0.0 { raw.clamp(-alpha_max, alpha_max) } else { raw };
            pose_vals.push(b0 + capped);
        }
        let mut pose_score = pose_vals.iter().sum::<f64>() / (pose_vals.len() as f64);
        // Clash guard smooth wall added to pose_score (higher worse)
        let mut clash_wall = 0.0;
        if let Some(ratio) = clash_ratio {
            if ratio < ratio_high {
                let u = ((ratio_high - ratio) / (ratio_high - ratio_low)).clamp(0.0, 1.0);
                clash_wall += wall_weight * (u * u * (3.0 - 2.0 * u));
            }
            if ratio < ratio_low {
                let t = (ratio_low - ratio) / ratio_low;
                clash_wall += wall_weight * t * t;
            }
        }
        pose_score += clash_wall;
        // VS affinity head ensemble
        let mut pkd_vals = Vec::with_capacity(vs_members.len());
        for m in &vs_members {
            let n_in = m.feature_mean.len();
            let raw = mlp_linear(m, &vfeats, n_in)?;
            pkd_vals.push(m.pkd_scale * raw + m.pkd_bias);
        }
        let predicted_pkd = pkd_vals.iter().sum::<f64>() / (pkd_vals.len() as f64);
        let mean_v = predicted_pkd;
        let variance = pkd_vals.iter().map(|v| (v - mean_v).powi(2)).sum::<f64>() / (pkd_vals.len() as f64);
        let ensemble_std = variance.sqrt();
        let confidence_tier = if ensemble_std <= high_max_std {
            "high"
        } else if ensemble_std <= medium_max_std {
            "medium"
        } else {
            "low"
        };
        let mut warnings: Vec<String> = Vec::new();
        if let Some(ha_val) = ha {
            if ha_val > 60.0 { warnings.push("heavy_atom_count>60".to_owned()); }
        }
        if let Some(r_val) = rotors {
            if r_val > 12.0 { warnings.push("rotor_count>12".to_owned()); }
        }
        if let Some(ratio) = clash_ratio {
            if ratio < 0.80 { warnings.push("clash_ratio<0.80".to_owned()); }
        }
        if ensemble_std > medium_max_std { warnings.push("high_ensemble_disagreement".to_owned()); }
        let warning = if warnings.is_empty() { None } else { Some(warnings.join("; ")) };
        let d = PyDict::new(py);
        d.set_item("pose_score", pose_score)?;
        d.set_item("predicted_pKd", predicted_pkd)?;
        d.set_item("vs_rank_score", -predicted_pkd)?;
        d.set_item("confidence_tier", confidence_tier)?;
        d.set_item("applicability_warning", warning)?;
        out.append(d)?;
    }
    Ok(out)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(score_r4_pose_vs_batch, module)?)?;
    Ok(())
}
