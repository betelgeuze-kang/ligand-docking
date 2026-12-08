use crate::model::{
    PlacementMode, SearchConfig, SearchInput, MAX_ANCHOR_COMBINATIONS,
    MAX_COMPATIBLE_SINGLE_ANCHOR_PAIRS,
};
use crate::{SearchError, SearchErrorCode};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct AnchorPair {
    pub ligand_anchor_index: usize,
    pub surface_index: usize,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct AnchorCombination {
    pub primary: AnchorPair,
    pub secondary: Option<AnchorPair>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CombinationSet {
    pub combinations: Vec<AnchorCombination>,
    pub compatible_single_pair_count: usize,
    pub compatible_dual_combination_count: usize,
    pub placement_mode: PlacementMode,
}

pub fn compatible_combinations(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<CombinationSet, SearchError> {
    let mut singles = Vec::new();
    for (surface_index, surface) in input.surface_samples.iter().enumerate() {
        for (ligand_anchor_index, ligand_anchor) in input.ligand_anchors.iter().enumerate() {
            if ligand_anchor.kind.is_compatible_with(surface.anchor_kind) {
                singles.push(AnchorPair {
                    ligand_anchor_index,
                    surface_index,
                });
                if singles.len() > MAX_COMPATIBLE_SINGLE_ANCHOR_PAIRS {
                    return Err(SearchError::new(
                        SearchErrorCode::TooManyItems,
                        format!(
                            "compatible single-anchor pairs exceed the cap of {MAX_COMPATIBLE_SINGLE_ANCHOR_PAIRS}"
                        ),
                    ));
                }
            }
        }
    }
    if singles.is_empty() {
        return Err(SearchError::new(
            SearchErrorCode::NoCompatibleAnchors,
            "no ligand anchor is chemically compatible with a receptor surface sample",
        ));
    }
    singles.sort_by_key(|pair| pair_key(input, *pair));
    let compatible_single_pair_count = singles.len();

    let mut duals = Vec::new();
    for (left_index, left) in singles.iter().copied().enumerate() {
        for right in singles[left_index + 1..].iter().copied() {
            if left.ligand_anchor_index == right.ligand_anchor_index
                || left.surface_index == right.surface_index
            {
                continue;
            }
            let source_distance = ligand_anchor_position(input, left)
                .minus(ligand_anchor_position(input, right))
                .norm();
            let target_distance = nominal_target(input, config, left)
                .minus(nominal_target(input, config, right))
                .norm();
            if source_distance <= 1.0e-12
                || target_distance <= 1.0e-12
                || (source_distance - target_distance).abs()
                    > config.dual_anchor_distance_tolerance_angstrom
            {
                continue;
            }
            let (primary, secondary) = if pair_key(input, left) < pair_key(input, right) {
                (left, right)
            } else {
                (right, left)
            };
            duals.push(AnchorCombination {
                primary,
                secondary: Some(secondary),
            });
            if duals.len() > MAX_ANCHOR_COMBINATIONS {
                return Err(SearchError::new(
                    SearchErrorCode::TooManyItems,
                    format!(
                        "compatible dual-anchor combinations exceed the cap of {MAX_ANCHOR_COMBINATIONS}"
                    ),
                ));
            }
        }
    }
    duals.sort_by_key(|combination| {
        (
            pair_key(input, combination.primary),
            pair_key(
                input,
                combination
                    .secondary
                    .expect("dual combination has secondary"),
            ),
        )
    });
    duals.dedup();
    let compatible_dual_combination_count = duals.len();
    #[cfg(feature = "research-instrumentation")]
    let duals = if config.per_sample_target_geometry {
        // R4 admission: keep only dual combinations whose per-sample endpoints
        // can be placed at the frozen ligand anchor distance (<= tolerance).
        let mut endpoint_cache: std::collections::HashMap<
            (usize, usize),
            Result<crate::targets::Endpoint, crate::targets::TargetStatus>,
        > = std::collections::HashMap::new();
        for pair in &singles {
            endpoint_cache
                .entry((pair.surface_index, pair.ligand_anchor_index))
                .or_insert_with(|| per_sample_endpoint(input, config, *pair));
        }
        duals
            .into_iter()
            .filter(|combination| {
                let secondary = combination
                    .secondary
                    .expect("dual combination has secondary");
                let resolve = |pair: AnchorPair| {
                    endpoint_cache
                        .get(&(pair.surface_index, pair.ligand_anchor_index))
                        .expect("compatible single is cached")
                };
                let (Ok(primary_endpoint), Ok(secondary_endpoint)) =
                    (resolve(combination.primary).clone(), resolve(secondary).clone())
                else {
                    return false;
                };
                let source_distance = ligand_anchor_position(input, combination.primary)
                    .minus(ligand_anchor_position(input, secondary))
                    .norm();
                crate::targets::coordinate_pair(
                    input.surface_samples[combination.primary.surface_index].position_angstrom,
                    &primary_endpoint,
                    input.surface_samples[secondary.surface_index].position_angstrom,
                    &secondary_endpoint,
                    source_distance,
                    config.per_sample_target_cap_angstrom,
                    config.dual_anchor_distance_tolerance_angstrom,
                )
                .is_ok()
            })
            .collect::<Vec<_>>()
    } else {
        duals
    };
    let (combinations, placement_mode) = if duals.is_empty() {
        (
            singles
                .into_iter()
                .map(|primary| AnchorCombination {
                    primary,
                    secondary: None,
                })
                .collect(),
            PlacementMode::SingleAnchorFallback,
        )
    } else {
        (duals, PlacementMode::DualAnchor)
    };
    if combinations.len() > MAX_ANCHOR_COMBINATIONS {
        return Err(SearchError::new(
            SearchErrorCode::TooManyItems,
            format!("anchor combinations exceed the cap of {MAX_ANCHOR_COMBINATIONS}"),
        ));
    }
    Ok(CombinationSet {
        combinations,
        compatible_single_pair_count,
        compatible_dual_combination_count,
        placement_mode,
    })
}

fn segment_clearance(
    start: crate::Vec3,
    end: crate::Vec3,
    center: crate::Vec3,
    radius: f64,
) -> f64 {
    let delta = end.minus(start);
    let length_squared = delta.dot(delta);
    if length_squared <= 1.0e-18 {
        return start.minus(center).norm() - radius;
    }
    let t = center.minus(start).dot(delta) / length_squared;
    let t = t.clamp(0.0, 1.0);
    start.plus(delta.scale(t)).minus(center).norm() - radius
}

fn nominal_target(input: &SearchInput, config: &SearchConfig, pair: AnchorPair) -> crate::Vec3 {
    let surface = input.surface_samples[pair.surface_index];
    let normal = surface
        .outward_normal
        .scale(1.0 / surface.outward_normal.norm());
    surface
        .position_angstrom
        .plus(normal.scale(config.placement_clearance_angstrom))
}

pub(crate) fn surface_target(
    input: &SearchInput,
    config: &SearchConfig,
    pair: AnchorPair,
) -> Result<crate::Vec3, SearchError> {
    let surface = input.surface_samples[pair.surface_index];
    let normal = surface
        .outward_normal
        .scale(1.0 / surface.outward_normal.norm());
    let base = surface
        .position_angstrom
        .plus(normal.scale(config.placement_clearance_angstrom));
    #[cfg(feature = "research-instrumentation")]
    if config.surface_clearance_recheck {
        // Bounded research-only correction. Contract:
        // - nominal target is unchanged if already clear;
        // - otherwise walk inward along the same normal by <= 1.5 A in 0.05 A
        //   steps, and accept only a point with >= 0.1 A clearance to every
        //   receptor atom;
        // - if no point qualifies, return an explicit failure; never fall back
        //   to the nominal (penetrating) target.
        let max_extra_angstrom: f64 = 1.5;
        let step_angstrom = 0.05;
        let margin_angstrom = 0.1;
        let gaps_at_nominal: Vec<f64> = input
            .receptor_atoms
            .iter()
            .map(|atom| {
                surface
                    .position_angstrom
                    .plus(normal.scale(config.placement_clearance_angstrom))
                    .minus(atom.position_angstrom)
                    .norm()
                    - atom.vdw_radius_angstrom
            })
            .collect();
        let mut clearance = config.placement_clearance_angstrom;
        let mut previous = surface.position_angstrom.plus(normal.scale(clearance));
        let limit = (max_extra_angstrom / step_angstrom).round() as usize;
        for _ in 0..=limit {
            let candidate = surface.position_angstrom.plus(normal.scale(clearance));
            let gaps: Vec<f64> = input
                .receptor_atoms
                .iter()
                .map(|atom| {
                    candidate
                        .minus(atom.position_angstrom)
                        .norm()
                        - atom.vdw_radius_angstrom
                })
                .collect();
            let min_gap = gaps.iter().copied().fold(f64::INFINITY, f64::min);
            let unblocked_min_gap = gaps
                .iter()
                .zip(gaps_at_nominal.iter())
                .filter(|(_, nominal)| **nominal >= margin_angstrom)
                .map(|(gap, _)| *gap)
                .fold(f64::INFINITY, f64::min);
            let segment_blocks = input
                .receptor_atoms
                .iter()
                .zip(gaps_at_nominal.iter())
                .filter(|(_, nominal)| **nominal >= margin_angstrom)
                .any(|(atom, _)| {
                    segment_clearance(
                        previous,
                        candidate,
                        atom.position_angstrom,
                        atom.vdw_radius_angstrom,
                    ) < margin_angstrom
                });
            if unblocked_min_gap < margin_angstrom || segment_blocks {
                return Err(SearchError::new(
                    SearchErrorCode::NoCompatibleAnchors,
                    "bounded correction would cross a second receptor wall",
                ));
            }
            if min_gap >= margin_angstrom {
                return Ok(candidate);
            }
            previous = candidate;
            clearance += step_angstrom;
        }
        return Err(SearchError::new(
            SearchErrorCode::NoCompatibleAnchors,
            "no collision-free surface target within the bounded 1.5 A correction",
        ));
    }
    Ok(base)
}
pub(crate) fn nominal_surface_target(
    input: &SearchInput,
    config: &SearchConfig,
    pair: AnchorPair,
) -> crate::Vec3 {
    let surface = input.surface_samples[pair.surface_index];
    let normal = surface.outward_normal.scale(1.0 / surface.outward_normal.norm());
    surface.position_angstrom.plus(normal.scale(config.placement_clearance_angstrom))
}

/// R4 endpoint resolution for one anchor pair (research-only).
#[cfg(feature = "research-instrumentation")]
pub(crate) fn per_sample_endpoint(
    input: &SearchInput,
    config: &SearchConfig,
    pair: AnchorPair,
) -> Result<crate::targets::Endpoint, crate::targets::TargetStatus> {
    let surface = input.surface_samples[pair.surface_index];
    let anchor = input.ligand_anchors[pair.ligand_anchor_index];
    let anchor_radius = input.ligand_atoms[anchor.atom_index].vdw_radius_angstrom;
    crate::targets::project_endpoint(
        surface.position_angstrom,
        &input.receptor_atoms,
        anchor_radius,
        config.per_sample_target_margin_angstrom,
        config.per_sample_target_cap_angstrom,
    )
}

/// R4 pair-coordinated target resolution (research-only).
#[cfg(feature = "research-instrumentation")]
pub(crate) fn per_sample_dual_target(
    input: &SearchInput,
    config: &SearchConfig,
    primary: AnchorPair,
    secondary: AnchorPair,
) -> Result<crate::targets::DualTarget, crate::targets::TargetStatus> {
    let primary_endpoint = per_sample_endpoint(input, config, primary)?;
    let secondary_endpoint = per_sample_endpoint(input, config, secondary)?;
    let source_distance = ligand_anchor_position(input, primary)
        .minus(ligand_anchor_position(input, secondary))
        .norm();
    crate::targets::coordinate_pair(
        input.surface_samples[primary.surface_index].position_angstrom,
        &primary_endpoint,
        input.surface_samples[secondary.surface_index].position_angstrom,
        &secondary_endpoint,
        source_distance,
        config.per_sample_target_cap_angstrom,
        config.dual_anchor_distance_tolerance_angstrom,
    )
}

pub(crate) fn ligand_anchor_position(input: &SearchInput, pair: AnchorPair) -> crate::Vec3 {
    let anchor = input.ligand_anchors[pair.ligand_anchor_index];
    input.ligand_atoms[anchor.atom_index].position_angstrom
}

fn pair_key(input: &SearchInput, pair: AnchorPair) -> (crate::SurfaceId, crate::AnchorId) {
    (
        input.surface_samples[pair.surface_index].id,
        input.ligand_anchors[pair.ligand_anchor_index].id,
    )
}

#[cfg(all(test, feature = "research-instrumentation"))]
mod surface_clearance_recheck_tests {
    use super::*;
    use crate::model::{
        AnchorKind, ReceptorAtom, SearchConfig, SearchInput, SurfaceId, SurfaceSample,
    };
    use crate::Vec3;

    fn input() -> SearchInput {
        SearchInput {
            source_seed: [1u8; 32],
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            legacy_all_atom_centroid: true,
            ligand_atoms: Vec::new(),
            ligand_anchors: Vec::new(),
            receptor_atoms: vec![
                ReceptorAtom {
                    position_angstrom: Vec3::new(0.0, 0.0, 0.0),
                    vdw_radius_angstrom: 1.7,
                    epsilon_kcal_per_mol: 0.2,
                    charge_elementary: 0.0,
                },
                ReceptorAtom {
                    position_angstrom: Vec3::new(3.2, 0.0, 0.0),
                    vdw_radius_angstrom: 1.3,
                    epsilon_kcal_per_mol: 0.2,
                    charge_elementary: 0.0,
                },
            ],
            surface_samples: vec![SurfaceSample {
                id: SurfaceId(0),
                position_angstrom: Vec3::new(1.7, 0.0, 0.0),
                outward_normal: Vec3::new(1.0, 0.0, 0.0),
                anchor_kind: AnchorKind::HydrogenBondAcceptor,
            }],
        }
    }

    #[test]
    fn recheck_moves_target_clear_of_a_neighbour_atom() {
        let input = input();
        let mut config = SearchConfig::default();
        config.surface_clearance_recheck = true;
        let pair = AnchorPair {
            ligand_anchor_index: 0,
            surface_index: 0,
        };
        let target = surface_target(&input, &config, pair).expect("clearance target");
        let min_gap = input
            .receptor_atoms
            .iter()
            .map(|atom| {
                target.minus(atom.position_angstrom).norm() - atom.vdw_radius_angstrom
            })
            .fold(f64::INFINITY, f64::min);
        assert!(min_gap >= 0.099, "target clearance {min_gap}");
        assert!(target.x > 4.6, "target should move inward, got {target:?}");
    }

    #[test]
    fn bounded_correction_fails_explicitly_when_no_solution_exists() {
        let mut input = input();
        input.receptor_atoms[1].vdw_radius_angstrom = 1.7;
        let mut config = SearchConfig::default();
        config.surface_clearance_recheck = true;
        let pair = AnchorPair {
            ligand_anchor_index: 0,
            surface_index: 0,
        };
        let error = surface_target(&input, &config, pair).expect_err("must fail");
        assert_eq!(error.code(), SearchErrorCode::NoCompatibleAnchors);
    }

    #[test]
    fn bounded_correction_rejects_crossing_a_second_wall() {
        let mut input = input();
        input.receptor_atoms[1].vdw_radius_angstrom = 1.4;
        input.receptor_atoms.push(ReceptorAtom {
            position_angstrom: Vec3::new(4.5, 0.0, 0.0),
            vdw_radius_angstrom: 0.1,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: 0.0,
        });
        let mut config = SearchConfig::default();
        config.surface_clearance_recheck = true;
        let pair = AnchorPair {
            ligand_anchor_index: 0,
            surface_index: 0,
        };
        let error = surface_target(&input, &config, pair).expect_err("must reject crossing");
        assert_eq!(error.code(), SearchErrorCode::NoCompatibleAnchors);
    }


    #[test]
    fn anchor_radius_clearance_uses_actual_post_transform_anchor() {
        let mut input = input();
        input.receptor_atoms.truncate(1);
        input.ligand_atoms = vec![crate::model::LigandAtom {
            position_angstrom: Vec3::new(0.0, 0.0, 0.0),
            vdw_radius_angstrom: 1.7,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: 0.0,
        }];
        input.ligand_anchors = vec![crate::model::LigandAnchor {
            id: crate::model::AnchorId(0),
            atom_index: 0,
            direction: Vec3::new(1.0, 0.0, 0.0),
            kind: AnchorKind::HydrogenBondAcceptor,
        }];
        let pair = AnchorPair { ligand_anchor_index: 0, surface_index: 0 };
        let orientations = vec![crate::Orientation {
            orientation_index: 0,
            raw_sequence_index: 0,
            quaternion: crate::Quaternion::new(0.0, 0.0, 0.0, 1.0),
        }];
        let combinations = vec![AnchorCombination { primary: pair, secondary: None }];
        let mut config = SearchConfig::default();
        config.generated_candidate_limit = 1;
        config.anchor_radius_clearance = true;
        let (candidates, _failures) = crate::surface::place_candidates(
            &input,
            &config,
            &orientations,
            &combinations,
            crate::model::PlacementMode::SingleAnchorFallback,
            None,
        ).expect("placement");
        assert_eq!(candidates.len(), 1);
        let anchor_gap = candidates[0].coordinates_angstrom[0]
            .minus(input.receptor_atoms[0].position_angstrom)
            .norm()
            - input.receptor_atoms[0].vdw_radius_angstrom
            - 1.7;
        assert!(anchor_gap >= 0.099, "anchor gap {anchor_gap}");
        assert!(candidates[0].coordinates_angstrom[0].x >= 3.49);
    }


    #[test]
    fn anchor_clearance_failure_is_recorded_in_native_ledger() {
        let mut input = input();
        input.receptor_atoms = vec![crate::model::ReceptorAtom {
            position_angstrom: Vec3::new(0.0, 0.0, 0.0),
            vdw_radius_angstrom: 10.0,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: 0.0,
        }];
        input.ligand_atoms = vec![crate::model::LigandAtom {
            position_angstrom: Vec3::new(0.0, 0.0, 0.0),
            vdw_radius_angstrom: 1.7,
            epsilon_kcal_per_mol: 0.2,
            charge_elementary: 0.0,
        }];
        input.ligand_anchors = vec![crate::model::LigandAnchor {
            id: crate::model::AnchorId(0), atom_index: 0,
            direction: Vec3::new(1.0, 0.0, 0.0), kind: AnchorKind::HydrogenBondAcceptor,
        }];
        let orientations = vec![crate::Orientation { orientation_index: 0, raw_sequence_index: 0, quaternion: crate::Quaternion::new(0.0, 0.0, 0.0, 1.0) }];
        let combinations = vec![AnchorCombination { primary: AnchorPair { ligand_anchor_index: 0, surface_index: 0 }, secondary: None }];
        let mut config = SearchConfig::default();
        config.generated_candidate_limit = 1;
        config.anchor_radius_clearance = true;
        let (candidates, failures) = crate::surface::place_candidates(&input, &config, &orientations, &combinations, crate::model::PlacementMode::SingleAnchorFallback, None).expect("placement");
        assert!(candidates.is_empty());
        assert_eq!(failures.len(), 1);
        assert_eq!(failures[0].stage, "anchor_clearance");
        assert_eq!(failures[0].slot_index, 0);
    }

    fn anchor_fixture() -> (SearchInput, SearchConfig, Vec<crate::Orientation>, Vec<AnchorCombination>) {
        let mut input = input();
        input.receptor_atoms.truncate(1);
        input.ligand_atoms = vec![crate::model::LigandAtom {
            position_angstrom: Vec3::new(1.0, 0.0, 0.0),
            vdw_radius_angstrom: 1.7, epsilon_kcal_per_mol: 0.2, charge_elementary: 0.0,
        }];
        input.ligand_anchors = vec![crate::model::LigandAnchor {
            id: crate::model::AnchorId(0), atom_index: 0,
            direction: Vec3::new(1.0, 0.0, 0.0), kind: AnchorKind::HydrogenBondAcceptor,
        }];
        let mut config = SearchConfig::default();
        config.generated_candidate_limit = 1;
        config.anchor_radius_clearance = true;
        let pair = AnchorPair { ligand_anchor_index: 0, surface_index: 0 };
        let orientations = vec![
            crate::Orientation { orientation_index: 0, raw_sequence_index: 0, quaternion: crate::Quaternion::new(0.0, 0.0, 0.0, 1.0) },
            crate::Orientation { orientation_index: 1, raw_sequence_index: 1, quaternion: crate::Quaternion::new(0.0, 0.0, 0.7071067811865476, 0.7071067811865476) },
        ];
        (input, config, orientations, vec![AnchorCombination { primary: pair, secondary: None }])
    }

    #[test]
    fn a2_t08_anchor_lands_on_target_for_different_orientations() {
        let (input, config, orientations, combinations) = anchor_fixture();
        for orientation in orientations {
            let (candidates, failures) = crate::surface::place_candidates(
                &input, &config, &[orientation], &combinations,
                crate::model::PlacementMode::SingleAnchorFallback, None,
            ).expect("placement");
            assert!(failures.is_empty());
            let anchor = candidates[0].coordinates_angstrom[0];
            let gap = anchor.minus(input.receptor_atoms[0].position_angstrom).norm()
                - input.receptor_atoms[0].vdw_radius_angstrom - 1.7;
            assert!(gap >= 0.099, "gap {gap}");
            assert!((3.5..3.7).contains(&anchor.x), "anchor {anchor:?}");
        }
    }

    #[test]
    fn a2_t12_same_input_is_deterministic() {
        let (input, config, orientations, combinations) = anchor_fixture();
        let first = crate::surface::place_candidates(
            &input, &config, &orientations[..1], &combinations,
            crate::model::PlacementMode::SingleAnchorFallback, None,
        ).expect("first").0;
        let second = crate::surface::place_candidates(
            &input, &config, &orientations[..1], &combinations,
            crate::model::PlacementMode::SingleAnchorFallback, None,
        ).expect("second").0;
        assert_eq!(first.len(), second.len());
        for (a, b) in first.iter().zip(second.iter()) {
            assert_eq!(a.coordinates_angstrom, b.coordinates_angstrom);
            assert_eq!(a.key, b.key);
        }
    }
    #[test]
    fn disabled_keeps_the_nominal_target() {
        let input = input();
        let config = SearchConfig::default();
        let pair = AnchorPair {
            ligand_anchor_index: 0,
            surface_index: 0,
        };
        let target = surface_target(&input, &config, pair).expect("clearance target");
        assert!((target.x - 3.2).abs() < 1.0e-12);
    }
}
