#![cfg(feature = "research-instrumentation")]
use betelgeuze_docking_search::{
    search_default, AnchorId, AnchorKind, LigandAnchor, LigandAtom, ReceptorAtom, SearchConfig,
    SearchInput, SurfaceId, SurfaceSample, Vec3,
};

#[test]
fn release_g2_rejects_legacy_all_atom_replay_authority() {
    let input = SearchInput {
        legacy_all_atom_centroid: true,
        ligand_atomic_numbers: Vec::new(),
        centroid_atom_indices: None,
        source_seed: [7u8; 32],
        ligand_atoms: vec![LigandAtom {
            position_angstrom: Vec3::new(0.0, 0.0, 0.0),
            vdw_radius_angstrom: 1.6,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: 0.1,
        }],
        ligand_anchors: vec![LigandAnchor {
            id: AnchorId(0),
            atom_index: 0,
            direction: Vec3::new(1.0, 0.0, 0.0),
            kind: AnchorKind::HydrogenBondDonor,
        }],
        receptor_atoms: vec![ReceptorAtom {
            position_angstrom: Vec3::new(10.0, 0.0, 0.0),
            vdw_radius_angstrom: 1.7,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: -0.1,
        }],
        surface_samples: vec![SurfaceSample {
            id: SurfaceId(0),
            position_angstrom: Vec3::new(4.0, 0.0, 0.0),
            outward_normal: Vec3::new(1.0, 0.0, 0.0),
            anchor_kind: AnchorKind::HydrogenBondAcceptor,
        }],
    };
    let config = SearchConfig {
        orientation_count: 2,
        generated_candidate_limit: 2,
        coarse_keep: 2,
        refinement_keep: 2,
        top_k: 1,
        ..SearchConfig::default()
    };
    std::env::set_var("B3G_ALLOCATION_POLICY", "G2_F1_MIXED");
    std::env::set_var("B3G_SNAPSHOT_PATH", "/nonexistent/gate-a.snapshot");
    let error = search_default(&input, &config).unwrap_err();
    std::env::remove_var("B3G_ALLOCATION_POLICY");
    std::env::remove_var("B3G_SNAPSHOT_PATH");
    assert!(
        error.detail().contains("test-only replay authority"),
        "{}",
        error.detail()
    );
}
