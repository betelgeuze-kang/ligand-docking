//! Compact deterministic backbone-dependent rotamer library (Wave 10A).
//!
//! Provenance / scope statement:
//!   This is a compact, deterministic, approximate rotamer table constructed
//!   from commonly published canonical chi1..chi4 rotamer definitions and a
//!   coarse 12x12 (30 degree) phi/psi backbone preference model.  It is NOT a
//!   copy of the full Dunbrack 2010 database (the database is not bundled in
//!   this repository); it is explicitly labeled compact/approximate and must
//!   not be represented as an exact Dunbrack 2010 table.  The table is static
//!   in code (zero external files, zero Torch), excludes GLY/ALA/PRO, and has
//!   deterministic ordering independent of thread scheduling or platform.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use sha2::{Digest, Sha256};

pub(crate) const LIBRARY_ID: &str = "betelgeuze.compact_rotamer_library/1.0.0";
pub(crate) const LIBRARY_PROVENANCE: &str = "compact deterministic table constructed from published canonical chi rotamer definitions + 12x12 (30 deg) phi/psi backbone bins; approximate, NOT exact Dunbrack 2010 database";
pub(crate) const BACKBONE_BINS: usize = 12;

#[derive(Clone, Copy, Debug)]
struct ResidueSpec {
    name: &'static str,
    n_chi: usize,
}

/// Standard flexible amino-acid types (20 standard minus GLY, ALA, PRO = 17).
/// Listed in deterministic residue-name order.
const RESIDUES: &[ResidueSpec] = &[
    ResidueSpec { name: "ARG", n_chi: 4 },
    ResidueSpec { name: "ASN", n_chi: 2 },
    ResidueSpec { name: "ASP", n_chi: 2 },
    ResidueSpec { name: "CYS", n_chi: 1 },
    ResidueSpec { name: "GLN", n_chi: 3 },
    ResidueSpec { name: "GLU", n_chi: 3 },
    ResidueSpec { name: "HIS", n_chi: 2 },
    ResidueSpec { name: "ILE", n_chi: 2 },
    ResidueSpec { name: "LEU", n_chi: 2 },
    ResidueSpec { name: "LYS", n_chi: 4 },
    ResidueSpec { name: "MET", n_chi: 3 },
    ResidueSpec { name: "PHE", n_chi: 2 },
    ResidueSpec { name: "SER", n_chi: 1 },
    ResidueSpec { name: "THR", n_chi: 1 },
    ResidueSpec { name: "TRP", n_chi: 2 },
    ResidueSpec { name: "TYR", n_chi: 2 },
    ResidueSpec { name: "VAL", n_chi: 1 },
];

/// One deterministic rotamer candidate.
#[derive(Clone, Debug)]
pub(crate) struct RotamerSample {
    pub(crate) chi_deg: [f64; 4],
    pub(crate) n_chi: usize,
    pub(crate) weight: f64,
}

fn residue_spec(name: &str) -> Option<ResidueSpec> {
    let up = name.trim().to_ascii_uppercase();
    RESIDUES.iter().copied().find(|r| r.name == up)
}

/// Deterministic coarse backbone region class from 12x12 (30 degree) phi/psi bins.
/// Classes: 0 helix/alpha, 1 beta/extended, 2 ppII/alphaL, 3 other/turn.
pub(crate) fn backbone_region(phi_deg: f64, psi_deg: f64) -> usize {
    let phi = wrap_deg(phi_deg);
    let psi = wrap_deg(psi_deg);
    let phi_bin = (((phi + 180.0).floor() / 30.0) as i32).rem_euclid(BACKBONE_BINS as i32);
    let psi_bin = (((psi + 180.0).floor() / 30.0) as i32).rem_euclid(BACKBONE_BINS as i32);
    let phi_c = -180.0 + 30.0 * (phi_bin as f64) + 15.0;
    let psi_c = -180.0 + 30.0 * (psi_bin as f64) + 15.0;
    if (-110.0..=-20.0).contains(&phi_c) && (-80.0..=10.0).contains(&psi_c) {
        0
    } else if phi_c <= -110.0 && (psi_c >= 40.0 || psi_c <= -20.0 || phi_c < -150.0) {
        1
    } else if (-110.0..=-20.0).contains(&phi_c) && (psi_c >= 90.0) {
        2
    } else {
        3
    }
}

#[inline]
fn wrap_deg(value: f64) -> f64 {
    let mut v = (value + 180.0).rem_euclid(360.0) - 180.0;
    if !v.is_finite() {
        v = 0.0;
    }
    v
}

/// Canonical chi values for one chi index (degrees), deterministic fixed order.
fn canonical_angles(residue: &str, chi_index: usize) -> &'static [f64] {
    match residue {
        "VAL" | "ILE" | "THR" => &[-60.0, 180.0, 60.0],
        "SER" | "CYS" => &[-60.0, 60.0, 180.0],
        "LEU" | "PHE" | "TYR" | "TRP" | "HIS" | "ASN" | "ASP" => {
            if chi_index == 0 { &[-60.0, 180.0, 60.0] } else { &[60.0, -60.0, 180.0] }
        }
        "GLU" | "GLN" | "MET" => {
            if chi_index == 0 { &[-60.0, 60.0, 180.0] } else if chi_index == 1 { &[-60.0, 60.0, 180.0] } else { &[180.0, -60.0, 60.0] }
        }
        "ARG" | "LYS" => {
            if chi_index < 2 { &[-60.0, 60.0, 180.0] } else { &[180.0, -60.0, 60.0] }
        }
        _ => &[],
    }
}

fn chi_weight(residue: &str, chi_index: usize, angle: f64, region: usize) -> f64 {
    let mut w: f64 = match angle as i32 {
        -60 => 0.62,
        60 => 0.34,
        180 => 0.42,
        _ => 0.20,
    };
    if chi_index == 0 {
        match region {
            0 => {
                if (angle + 60.0).abs() < 1.0 { w *= 1.50; }
                if (angle - 60.0).abs() < 1.0 { w *= 0.70; }
            }
            1 => {
                if (angle - 180.0).abs() < 1.0 { w *= 1.55; }
                if (angle + 60.0).abs() < 1.0 { w *= 0.85; }
            }
            2 => {
                if (angle - 60.0).abs() < 1.0 { w *= 1.35; }
                if (angle + 60.0).abs() < 1.0 { w *= 1.05; }
            }
            _ => {}
        }
    }
    // Residue-specific canonical preferences (compact approximate literature motifs).
    match (residue, chi_index) {
        ("VAL", 0) | ("ILE", 0) => {
            if angle == -60.0 { w *= 1.15; }
            if angle == 60.0 { w *= 0.80; }
        }
        ("LEU", 1) | ("PHE", 1) | ("TYR", 1) | ("TRP", 1) => {
            if angle == 60.0 { w *= 1.30; }
        }
        ("ASN", 1) | ("ASP", 1) | ("HIS", 1) => {
            if angle == -60.0 { w *= 1.20; }
        }
        ("MET", 2) => {
            if angle == 180.0 { w *= 1.25; }
        }
        ("ARG", 3) | ("LYS", 3) => {
            if angle == 180.0 { w *= 1.25; }
        }
        _ => {}
    }
    w.max(1.0e-6)
}

fn generate_rotamers(spec: ResidueSpec, phi_deg: f64, psi_deg: f64) -> Vec<RotamerSample> {
    let region = backbone_region(phi_deg, psi_deg);
    let mut out = Vec::new();
    let mut current = [0.0f64; 4];
    fn rec(
        residue: &str,
        n_chi: usize,
        idx: usize,
        region: usize,
        current: &mut [f64; 4],
        weight: f64,
        out: &mut Vec<RotamerSample>,
    ) {
        if idx == n_chi {
            out.push(RotamerSample { chi_deg: *current, n_chi, weight });
            return;
        }
        for &angle in canonical_angles(residue, idx) {
            current[idx] = angle;
            let w = weight * chi_weight(residue, idx, angle, region);
            rec(residue, n_chi, idx + 1, region, current, w, out);
        }
    }
    rec(spec.name, spec.n_chi, 0, region, &mut current, 1.0, &mut out);
    // Normalize weights; deterministic sort: weight desc, then chi values lexicographic.
    let sum: f64 = out.iter().map(|r| r.weight).sum::<f64>().max(1.0e-12);
    for r in &mut out {
        r.weight /= sum;
    }
    out.sort_by(|a, b| {
        b.weight.total_cmp(&a.weight).then_with(|| {
            for i in 0..4 {
                let ord = a.chi_deg[i].total_cmp(&b.chi_deg[i]);
                if ord != std::cmp::Ordering::Equal {
                    return ord;
                }
            }
            std::cmp::Ordering::Equal
        })
    });
    out
}

/// Deterministic Top-K rotamers for a flexible residue and backbone phi/psi.
pub(crate) fn top_k_rotamers(
    residue_name: &str,
    phi_deg: f64,
    psi_deg: f64,
    k: usize,
) -> Result<Vec<RotamerSample>, String> {
    let spec = residue_spec(residue_name)
        .ok_or_else(|| format!("flex_residues_invalid: unsupported or non-flexible residue '{residue_name}' (GLY/ALA/PRO excluded)"))?;
    if k == 0 || k > 16 {
        return Err("k must be in [1, 16]".to_owned());
    }
    let mut all = generate_rotamers(spec, phi_deg, psi_deg);
    all.truncate(k.min(all.len()));
    Ok(all)
}

/// Stable SHA-256 hash of the full deterministic table at canonical backbone bins.
fn table_hash() -> String {
    let mut hasher = Sha256::new();
    hasher.update(LIBRARY_ID.as_bytes());
    for resid in RESIDUES {
        hasher.update(resid.name.as_bytes());
        for phi_bin in 0..BACKBONE_BINS {
            for psi_bin in 0..BACKBONE_BINS {
                let phi = -180.0 + 30.0 * (phi_bin as f64) + 15.0;
                let psi = -180.0 + 30.0 * (psi_bin as f64) + 15.0;
                let rots = generate_rotamers(*resid, phi, psi);
                for r in rots.iter().take(3) {
                    hasher.update([r.n_chi as u8]);
                    for i in 0..4 {
                        hasher.update(r.chi_deg[i].to_bits().to_le_bytes());
                    }
                    hasher.update(r.weight.to_bits().to_le_bytes());
                }
            }
        }
    }
    hasher.finalize().iter().map(|b| format!("{b:02x}")).collect()
}

#[pyfunction]
fn flex_rotamer_library_info() -> PyResult<PyObject> {
    Python::with_gil(|py| {
        let d = PyDict::new(py);
        d.set_item("library_id", LIBRARY_ID)?;
        d.set_item("provenance", LIBRARY_PROVENANCE)?;
        d.set_item("approximate", true)?;
        d.set_item("exact_dunbrack_2010", false)?;
        d.set_item("backbone_bins", BACKBONE_BINS)?;
        d.set_item("bin_size_deg", 30.0)?;
        d.set_item("n_residue_types", RESIDUES.len())?;
        d.set_item("residue_types", RESIDUES.iter().map(|r| r.name).collect::<Vec<_>>())?;
        d.set_item("excluded", vec!["GLY", "ALA", "PRO"])?;
        d.set_item("table_sha256", table_hash())?;
        d.set_item("deterministic", true)?;
        d.set_item("external_files", false)?;
        d.set_item("claim_safe", false)?;
        Ok(d.into())
    })
}

#[pyfunction]
fn flex_rotamer_residue_names() -> Vec<String> {
    RESIDUES.iter().map(|r| r.name.to_owned()).collect()
}

#[pyfunction]
#[pyo3(signature = (residue_name, phi_deg, psi_deg, k=3))]
fn flex_rotamer_top_k<'py>(
    py: Python<'py>,
    residue_name: &str,
    phi_deg: f64,
    psi_deg: f64,
    k: usize,
) -> PyResult<&'py PyList> {
    if !phi_deg.is_finite() || !psi_deg.is_finite() {
        return Err(PyValueError::new_err("phi_deg and psi_deg must be finite"));
    }
    let samples = top_k_rotamers(residue_name, phi_deg, psi_deg, k)
        .map_err(PyValueError::new_err)?;
    let out = PyList::empty(py);
    for sample in samples {
        let d = PyDict::new(py);
        d.set_item(
            "chi_deg",
            (0..sample.n_chi).map(|i| sample.chi_deg[i]).collect::<Vec<_>>(),
        )?;
        d.set_item("chi4_padded_deg", sample.chi_deg.to_vec())?;
        d.set_item("n_chi", sample.n_chi)?;
        d.set_item("weight", sample.weight)?;
        out.append(d)?;
    }
    Ok(out)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(flex_rotamer_library_info, module)?)?;
    module.add_function(wrap_pyfunction!(flex_rotamer_residue_names, module)?)?;
    module.add_function(wrap_pyfunction!(flex_rotamer_top_k, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn residue_types_exclude_gly_ala_pro_and_are_deterministic() {
        assert_eq!(RESIDUES.len(), 17);
        for name in ["GLY", "ALA", "PRO"] {
            assert!(residue_spec(name).is_none());
            assert!(top_k_rotamers(name, 0.0, 0.0, 3).is_err());
        }
        for name in RESIDUES.iter().map(|r| r.name) {
            let expected = if RESIDUES.iter().find(|r| r.name == name).unwrap().n_chi == 1 { 3 } else { 4 };
            let a = top_k_rotamers(name, -60.0, -45.0, 4).unwrap();
            let b = top_k_rotamers(name, -60.0, -45.0, 4).unwrap();
            assert_eq!(a.len(), expected);
            assert_eq!(a.len(), b.len());
            for (x, y) in a.iter().zip(b.iter()) {
                assert_eq!(x.chi_deg.map(f64::to_bits), y.chi_deg.map(f64::to_bits));
                assert_eq!(x.weight.to_bits(), y.weight.to_bits());
            }
            assert!(a.windows(2).all(|w| w[0].weight >= w[1].weight));
        }
    }

    #[test]
    fn table_hash_is_stable_and_backbone_sensitive() {
        let h1 = table_hash();
        let h2 = table_hash();
        assert_eq!(h1, h2);
        assert_eq!(h1.len(), 64);
        let helix = top_k_rotamers("LEU", -60.0, -45.0, 1).unwrap();
        let beta = top_k_rotamers("LEU", -135.0, 135.0, 1).unwrap();
        assert!(helix[0].chi_deg[0] == -60.0);
        assert!(beta[0].chi_deg[0] == 180.0);
    }
}
