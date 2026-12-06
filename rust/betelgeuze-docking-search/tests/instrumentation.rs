#![cfg(feature = "research-instrumentation")]

use betelgeuze_docking_search::{
    AnchorId, AnchorKind, EnergyForceEvaluator, EnergyTerms, LigandAnchor, LigandAtom, ReceptorAtom, SearchInput,
    ShortRangeConfig, ShortRangeEvaluator, SurfaceId, SurfaceSample, Vec3,
};

fn fixture() -> SearchInput {
    SearchInput {
            legacy_all_atom_centroid: true,
        ligand_atomic_numbers: Vec::new(),
        centroid_atom_indices: None,
        source_seed: [9; 32],
        ligand_atoms: vec![
            LigandAtom {
                position_angstrom: Vec3::new(-0.7, 0.1, 0.0),
                vdw_radius_angstrom: 1.5,
                epsilon_kcal_per_mol: 0.18,
                charge_elementary: 0.35,
            },
            LigandAtom {
                position_angstrom: Vec3::new(0.8, -0.2, 0.3),
                vdw_radius_angstrom: 1.7,
                epsilon_kcal_per_mol: 0.24,
                charge_elementary: -0.25,
            },
            LigandAtom {
                position_angstrom: Vec3::new(0.0, 0.9, -0.4),
                vdw_radius_angstrom: 1.6,
                epsilon_kcal_per_mol: 0.21,
                charge_elementary: -0.10,
            },
        ],
        ligand_anchors: vec![LigandAnchor {
            id: AnchorId(1),
            atom_index: 0,
            direction: Vec3::new(1.0, 0.0, 0.0),
            kind: AnchorKind::Hydrophobe,
        }],
        receptor_atoms: vec![
            ReceptorAtom {
                position_angstrom: Vec3::new(4.0, 2.0, 1.0),
                vdw_radius_angstrom: 1.8,
                epsilon_kcal_per_mol: 0.16,
                charge_elementary: -0.30,
            },
            ReceptorAtom {
                position_angstrom: Vec3::new(-3.5, 4.0, -2.0),
                vdw_radius_angstrom: 1.6,
                epsilon_kcal_per_mol: 0.12,
                charge_elementary: 0.20,
            },
        ],
        surface_samples: vec![SurfaceSample {
            id: SurfaceId(1),
            position_angstrom: Vec3::new(2.0, 0.0, 0.0),
            outward_normal: Vec3::new(1.0, 0.0, 0.0),
            anchor_kind: AnchorKind::Hydrophobe,
        }],
    }
}

fn shifted(base: &[Vec3], delta: Vec3) -> Vec<Vec3> {
    base.iter().map(|p| p.plus(delta)).collect()
}

fn assert_terms_match(positions: &[Vec3]) {
    let input = fixture();
    let config = ShortRangeConfig::default();
    let mut reference = ShortRangeEvaluator::from_input(&input, config).expect("evaluator");
    let mut forces = vec![Vec3::default(); positions.len()];
    let energy = reference
        .energy_and_forces(positions, &mut forces)
        .expect("energy");
    let mut observed = ShortRangeEvaluator::from_input(&input, config).expect("evaluator");
    let mut observed_forces = vec![Vec3::default(); positions.len()];
    let (observed_energy, terms): (f64, EnergyTerms) = observed
        .energy_terms(positions, &mut observed_forces)
        .expect("terms");
    assert_eq!(observed_energy, energy, "the observation call must return the same total");
    assert_eq!(observed_forces, forces, "forces must be unchanged by observation");
    let total = terms.total();
    assert!(terms.shape.is_finite() && terms.lj.is_finite() && terms.coulomb.is_finite());
    let tolerance = 1e-9 * energy.abs().max(1.0);
    assert!(
        (total - energy).abs() <= tolerance,
        "terms total {total} != combined energy {energy} (tol {tolerance})"
    );
}

#[test]
fn energy_terms_total_equals_combined_energy_for_reference_positions() {
    let input = fixture();
    let base: Vec<_> = input
        .ligand_atoms
        .iter()
        .map(|atom| atom.position_angstrom)
        .collect();
    assert_terms_match(&base);
}

#[test]
fn energy_terms_total_equals_combined_energy_for_displaced_positions() {
    let input = fixture();
    let base: Vec<_> = input
        .ligand_atoms
        .iter()
        .map(|atom| atom.position_angstrom)
        .collect();
    for delta in [
        Vec3::new(0.3, -0.2, 0.15),
        Vec3::new(-1.1, 0.7, 0.4),
        Vec3::new(0.05, 0.05, -0.05),
    ] {
        assert_terms_match(&shifted(&base, delta));
    }
}

#[test]
fn energy_terms_separate_nonzero_channels() {
    let input = fixture();
    let base: Vec<_> = input
        .ligand_atoms
        .iter()
        .map(|atom| atom.position_angstrom)
        .collect();
    let mut evaluator = ShortRangeEvaluator::from_input(&input, ShortRangeConfig::default())
        .expect("evaluator");
    let mut forces = vec![Vec3::default(); base.len()];
    let (_, terms): (f64, EnergyTerms) = evaluator.energy_terms(&base, &mut forces).expect("terms");
    assert!(
        terms.shape.abs() < 1e-12,
        "shape strain is zero at the reference geometry"
    );
    assert!(terms.lj.abs() > 0.0, "receptor contact channel is active");
    let mut deformed = base.clone();
    deformed[0] = deformed[0].plus(Vec3::new(0.25, 0.0, 0.0));
    let mut forces2 = vec![Vec3::default(); deformed.len()];
    let (_, strained): (f64, EnergyTerms) = evaluator.energy_terms(&deformed, &mut forces2).expect("terms");
    assert!(
        strained.shape.abs() > 0.0,
        "shape strain is nonzero when internal geometry changes"
    );
}

const KCAL: f64 = 332.063_713; // Coulomb constant used by the crate.

fn single_pair(distance: f64, ligand_charge: f64, receptor_charge: f64) -> SearchInput {
    SearchInput {
            legacy_all_atom_centroid: true,
        ligand_atomic_numbers: Vec::new(),
        centroid_atom_indices: None,
        source_seed: [1; 32],
        ligand_atoms: vec![LigandAtom {
            position_angstrom: Vec3::new(0.0, 0.0, 0.0),
            vdw_radius_angstrom: 1.5,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: ligand_charge,
        }],
        ligand_anchors: vec![],
        receptor_atoms: vec![ReceptorAtom {
            position_angstrom: Vec3::new(distance, 0.0, 0.0),
            vdw_radius_angstrom: 1.7,
            epsilon_kcal_per_mol: 0.15,
            charge_elementary: receptor_charge,
        }],
        surface_samples: vec![],
    }
}

fn expected_pair(distance: f64, ligand_charge: f64, receptor_charge: f64) -> (f64, f64) {
    let softcore = 0.25_f64;
    let soft = distance.hypot(softcore);
    let sigma = (1.5_f64 + 1.7) / 2.0_f64.powf(1.0 / 6.0);
    let epsilon = (0.2_f64 * 0.15).sqrt();
    let sr = sigma / soft;
    let sr6 = sr.powi(6);
    let lj = 4.0 * epsilon * (sr6 * sr6 - sr6);
    let coulomb = KCAL * ligand_charge * receptor_charge / 4.0 / soft;
    let switch = if distance <= 10.0 {
        1.0
    } else if distance >= 12.0 {
        0.0
    } else {
        let t = (distance - 10.0) / 2.0;
        1.0 - 10.0 * t.powi(3) + 15.0 * t.powi(4) - 6.0 * t.powi(5)
    };
    (switch * lj, switch * coulomb)
}

#[test]
fn switching_boundary_terms_match_closed_form() {
    for distance in [9.9, 10.0, 10.5, 11.0, 11.9] {
        let input = single_pair(distance, 0.3, -0.2);
        let mut evaluator =
            ShortRangeEvaluator::from_input(&input, ShortRangeConfig::default()).expect("evaluator");
        let positions = vec![Vec3::new(0.0, 0.0, 0.0)];
        let mut forces = vec![Vec3::default(); 1];
        let (energy, terms) = evaluator.energy_terms(&positions, &mut forces).expect("terms");
        let (lj, coulomb) = expected_pair(distance, 0.3, -0.2);
        assert!((terms.lj - lj).abs() <= 1e-9 * lj.abs().max(1.0), "lj at {distance}");
        assert!(
            (terms.coulomb - coulomb).abs() <= 1e-9 * coulomb.abs().max(1.0),
            "coulomb at {distance}"
        );
        assert!((terms.total() - energy).abs() <= 1e-9 * energy.abs().max(1.0));
    }
    // At the cutoff the pair contributes nothing.
    let input = single_pair(12.0, 0.3, -0.2);
    let mut evaluator =
        ShortRangeEvaluator::from_input(&input, ShortRangeConfig::default()).expect("evaluator");
    let mut forces = vec![Vec3::default(); 1];
    let (_, terms) = evaluator
        .energy_terms(&[Vec3::new(0.0, 0.0, 0.0)], &mut forces)
        .expect("terms");
    assert_eq!(terms.lj, 0.0);
    assert_eq!(terms.coulomb, 0.0);
}

#[test]
fn opposite_charges_cancel_in_coulomb_channel() {
    let mut left = single_pair(6.0, 0.5, 0.4);
    if let Some(atom) = left.receptor_atoms.first_mut() {
        atom.position_angstrom = Vec3::new(-6.0, 0.0, 0.0);
    }
    let mut right = single_pair(6.0, 0.5, -0.4);
    if let Some(atom) = right.receptor_atoms.first_mut() {
        atom.position_angstrom = Vec3::new(6.0, 0.0, 0.0);
    }
    left.receptor_atoms.extend(right.receptor_atoms);
    let mut evaluator =
        ShortRangeEvaluator::from_input(&left, ShortRangeConfig::default()).expect("evaluator");
    let positions = vec![Vec3::new(0.0, 0.0, 0.0)];
    let mut forces = vec![Vec3::default(); 1];
    let (_, terms) = evaluator.energy_terms(&positions, &mut forces).expect("terms");
    assert!(terms.coulomb.abs() <= 1e-12, "coulomb should cancel: {}", terms.coulomb);
    assert!(terms.lj.is_finite() && terms.lj != 0.0, "lj channel stays active");
}

#[test]
fn lj_channels_match_closed_form_and_sum() {
    let input = fixture();
    let reference: Vec<Vec3> = input.ligand_atoms.iter().map(|a| a.position_angstrom).collect();
    let mut evaluator =
        ShortRangeEvaluator::from_reference_positions(&input.ligand_atoms, &reference, &input.receptor_atoms, ShortRangeConfig::default())
            .expect("evaluator");
    let positions = reference.clone();
    let mut forces = vec![Vec3::default(); positions.len()];
    let (_, terms) = evaluator.energy_terms(&positions, &mut forces).expect("terms");
    let (rep, att) = terms.lj_channels();
    assert!(rep >= 0.0 && att >= 0.0, "channel magnitudes must be non-negative");
    let rel = (terms.lj - (rep - att)).abs() / terms.lj.abs().max(1.0);
    assert!(rel < 1e-12, "lj != rep - att: rel={rel}");
    assert!((terms.total() - (terms.shape + terms.lj + terms.coulomb)).abs() < 1e-12);
}

#[test]
fn lj_channels_are_switch_zeroed_at_cutoff() {
    let input = fixture();
    let reference: Vec<Vec3> = input.ligand_atoms.iter().map(|a| a.position_angstrom).collect();
    // Move the ligand 20 A away: beyond the 12 A cutoff, all receptor channels must vanish.
    let far: Vec<Vec3> = reference.iter().map(|p| p.plus(Vec3::new(20.0, 0.0, 0.0))).collect();
    let mut evaluator =
        ShortRangeEvaluator::from_reference_positions(&input.ligand_atoms, &reference, &input.receptor_atoms, ShortRangeConfig::default())
            .expect("evaluator");
    let mut forces = vec![Vec3::default(); far.len()];
    let (_, terms) = evaluator.energy_terms(&far, &mut forces).expect("terms");
    let (rep, att) = terms.lj_channels();
    assert_eq!(rep, 0.0);
    assert_eq!(att, 0.0);
    assert_eq!(terms.coulomb, 0.0);
}
