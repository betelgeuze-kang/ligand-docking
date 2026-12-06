#![allow(dead_code)]
//! Deterministic synthetic search probe used to compare feature-off and
//! feature-on builds. Prints bit-exact energies and coordinates; the caller
//! diffs the two outputs.

use betelgeuze_docking_search::{
    search_short_range, AnchorId, AnchorKind, LigandAnchor, LigandAtom, ReceptorAtom, SearchConfig,
    SearchInput, ShortRangeConfig, SurfaceId, SurfaceSample, Vec3,
};

fn bits(value: f64) -> String {
    format!("{:016x}", value.to_bits())
}

fn coordinates(values: &[Vec3]) -> String {
    values
        .iter()
        .map(|v| format!("{}/{}/{}", bits(v.x), bits(v.y), bits(v.z)))
        .collect::<Vec<_>>()
        .join(",")
}

fn main() {
    let input = SearchInput {
            legacy_all_atom_centroid: false,
        ligand_atomic_numbers: Vec::new(),
        centroid_atom_indices: None,
        source_seed: [7; 32],
        ligand_atoms: vec![
            LigandAtom { position_angstrom: Vec3::new(-0.6, 0.2, 0.1), vdw_radius_angstrom: 1.5, epsilon_kcal_per_mol: 0.18, charge_elementary: 0.3 },
            LigandAtom { position_angstrom: Vec3::new(0.7, -0.3, 0.2), vdw_radius_angstrom: 1.6, epsilon_kcal_per_mol: 0.22, charge_elementary: -0.2 },
            LigandAtom { position_angstrom: Vec3::new(0.1, 0.8, -0.3), vdw_radius_angstrom: 1.7, epsilon_kcal_per_mol: 0.2, charge_elementary: 0.1 },
        ],
        ligand_anchors: vec![LigandAnchor {
            id: AnchorId(1),
            atom_index: 0,
            direction: Vec3::new(1.0, 0.1, 0.0),
            kind: AnchorKind::Hydrophobe,
        }],
        receptor_atoms: vec![
            ReceptorAtom { position_angstrom: Vec3::new(4.0, 1.0, 0.5), vdw_radius_angstrom: 1.8, epsilon_kcal_per_mol: 0.15, charge_elementary: -0.3 },
            ReceptorAtom { position_angstrom: Vec3::new(-3.0, 4.0, -1.5), vdw_radius_angstrom: 1.6, epsilon_kcal_per_mol: 0.12, charge_elementary: 0.2 },
            ReceptorAtom { position_angstrom: Vec3::new(1.5, -3.0, 2.0), vdw_radius_angstrom: 1.7, epsilon_kcal_per_mol: 0.14, charge_elementary: -0.1 },
            ReceptorAtom { position_angstrom: Vec3::new(5.0, -2.0, -2.0), vdw_radius_angstrom: 1.5, epsilon_kcal_per_mol: 0.1, charge_elementary: 0.25 },
        ],
        surface_samples: vec![
            SurfaceSample { id: SurfaceId(1), position_angstrom: Vec3::new(2.0, 0.5, 0.2), outward_normal: Vec3::new(1.0, 0.0, 0.0), anchor_kind: AnchorKind::Hydrophobe },
            SurfaceSample { id: SurfaceId(2), position_angstrom: Vec3::new(0.5, 2.2, 0.0), outward_normal: Vec3::new(0.0, 1.0, 0.0), anchor_kind: AnchorKind::Hydrophobe },
        ],
    };
    let config = SearchConfig {
        orientation_count: 4,
        generated_candidate_limit: 8,
        coarse_keep: 4,
        refinement_keep: 2,
        top_k: 2,
        refinement_steps: 2,
        ..SearchConfig::default()
    };
    let result = search_short_range(&input, &config, ShortRangeConfig::default()).expect("search");
    println!("observations={}", result.refinement_observations.len());
    let mut calls_ok = true;
    for observation in &result.refinement_observations {
        let moved = observation
            .pre_coordinates_angstrom
            .iter()
            .zip(&observation.post_coordinates_angstrom)
            .map(|(a, b)| {
                let dx = a[0] - b[0];
                let dy = a[1] - b[1];
                let dz = a[2] - b[2];
                (dx * dx + dy * dy + dz * dz).sqrt()
            })
            .fold(0.0_f64, f64::max);
        if observation.error.is_none() && observation.evaluator_calls != config.refinement_steps + 1 {
            calls_ok = false;
        }
        println!(
            "obs slot={} calls={} moved={} energy={} error={}",
            observation.slot_index,
            observation.evaluator_calls,
            bits(moved),
            observation.energy_kcal_per_mol.map(bits).unwrap_or_else(|| "-".into()),
            observation.error.is_some(),
        );
    }
    println!("refinement_selected={} calls_ok={}", result.receipt.refinement_selected_count, calls_ok);
    assert_eq!(
        result.refinement_observations.len(),
        result.receipt.refinement_selected_count,
        "one observation per production refinement call"
    );
    assert!(calls_ok, "each observation reports steps+1 evaluator calls");
}
