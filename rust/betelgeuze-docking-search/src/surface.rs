use crate::anchors::{ligand_anchor_position, nominal_surface_target, surface_target, AnchorCombination, AnchorPair};
use crate::model::{CandidateKey, PlacementMode, SearchConfig, SearchInput};
use crate::prune::SelectionCounters;
use crate::{Orientation, Quaternion, SearchError, SearchErrorCode, Vec3};

#[derive(Clone, Debug, PartialEq)]
pub struct PlacementFailure {
    pub slot_index: usize,
    pub stage: &'static str,
    pub reason: &'static str,
    /// Scope A: clearance-ladder classification (one of the FAILURE_CLASS values).
    pub failure_class: &'static str,
    /// Scope A: predicate that blocked placement (`POINT`, `ANCHOR`, `BOTH`, `NONE`).
    pub binding_predicate: &'static str,
    /// Scope A: terminal disposition (`placement_clearance_rejected` or `transform_or_clearance_failed`).
    pub disposition: &'static str,
}

#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Candidate {
    pub slot_index: usize,
    pub key: CandidateKey,
    pub placement_mode: PlacementMode,
    pub coordinates_angstrom: Vec<Vec3>,
    pub anchor_alignment_cosine: f64,
    pub anchor_fit_rmsd_angstrom: f64,
    pub coarse_score: f64,
    pub detailed_score: f64,
    pub energy_kcal_per_mol: f64,
    pub minimum_receptor_gap_angstrom: Option<f64>,
    #[cfg(feature = "research-instrumentation")]
    pub energy_terms: Option<crate::short_range::EnergyTerms>,
}

pub(crate) fn place_candidates(
    input: &SearchInput,
    config: &SearchConfig,
    orientation_values: &[Orientation],
    combinations: &[AnchorCombination],
    placement_mode: PlacementMode,
    #[cfg(feature = "research-instrumentation")]
    manifest_out: Option<&mut Vec<crate::allocation::AllocationEntry>>,
) -> Result<(Vec<Candidate>, Vec<PlacementFailure>), SearchError> {
    place_candidates_inner(
        input,
        config,
        orientation_values,
        combinations,
        placement_mode,
        #[cfg(feature = "research-instrumentation")]
        manifest_out,
        None,
    )
}

/// Research-only placement pass that fills [`SelectionCounters`] from the
/// placement loop. Coordinates, fitting, and failure classification use the
/// same code path as [`place_candidates`]; only observation is added.
#[cfg(feature = "research-instrumentation")]
pub(crate) fn place_candidates_instrumented(
    input: &SearchInput,
    config: &SearchConfig,
    orientation_values: &[Orientation],
    combinations: &[AnchorCombination],
    placement_mode: PlacementMode,
    counters: &mut SelectionCounters,
) -> Result<(Vec<Candidate>, Vec<PlacementFailure>), SearchError> {
    place_candidates_inner(
        input,
        config,
        orientation_values,
        combinations,
        placement_mode,
        None,
        Some(counters),
    )
}

fn place_candidates_inner(
    input: &SearchInput,
    config: &SearchConfig,
    orientation_values: &[Orientation],
    combinations: &[AnchorCombination],
    placement_mode: PlacementMode,
    #[cfg(feature = "research-instrumentation")]
    manifest_out: Option<&mut Vec<crate::allocation::AllocationEntry>>,
    mut counters: Option<&mut SelectionCounters>,
) -> Result<(Vec<Candidate>, Vec<PlacementFailure>), SearchError> {
    let full_grid_count = orientation_values
        .len()
        .checked_mul(combinations.len())
        .ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "candidate slot count overflowed",
            )
        })?;
    let allocated_count = config.generated_candidate_limit.min(full_grid_count);
    #[cfg(feature = "research-instrumentation")]
    let allocation_plan = crate::allocation::plan(
        input,
        config,
        orientation_values,
        combinations,
        allocated_count,
        crate::allocation::AllocationPolicy::from_env(),
    )?;
    let mut candidates = Vec::with_capacity(allocated_count);
    let mut failures: Vec<PlacementFailure> = Vec::new();
    for slot_index in 0..allocated_count {
        if let Some(counters) = counters.as_deref_mut() {
            counters.placement_attempts += 1;
        }
        // Default path: a deterministic diagonal grid traversal. For every fixed
        // orientation, epoch 0..C visits every combination exactly once, so the
        // full sequence is a bijection. Every first O-slot block covers all
        // orientations while spreading those rows across the combination axis.
        // Research path: the frozen allocator selects the (orientation,
        // combination) pair; G0_BASELINE reproduces the diagonal exactly.
        #[cfg(feature = "research-instrumentation")]
        let (orientation_index, combination_index) = {
            let slot = &allocation_plan.slots[slot_index];
            (slot.orientation_index, slot.combination_index)
        };
        #[cfg(not(feature = "research-instrumentation"))]
        let (orientation_index, combination_index) = {
            let orientation_index = slot_index % orientation_values.len();
            let epoch = slot_index / orientation_values.len();
            let combination_index =
                ((orientation_index * combinations.len()) / orientation_values.len() + epoch)
                    % combinations.len();
            (orientation_index, combination_index)
        };
        let orientation = &orientation_values[orientation_index];
        let combination = &combinations[combination_index];
        let mut nominal_config = config.clone();
        #[cfg(feature = "research-instrumentation")]
        {
            nominal_config.surface_clearance_recheck = false;
            nominal_config.anchor_radius_clearance = false;
        }
        let (rotation, mut translation, fit_rmsd) = if let Some(secondary) = combination.secondary {
            match dual_transform(
                input,
                &nominal_config,
                orientation.quaternion,
                combination.primary,
                secondary,
            ) {
                Ok(transform) => transform,
                Err(error) => {
                    if let Some(counters) = counters.as_deref_mut() {
                        counters.placement_failures += 1;
                    }
                    failures.push(PlacementFailure { slot_index, stage: "dual_transform", reason: "transform_or_clearance_failed", failure_class: "TRANSFORM_CLEARANCE_FAILED", binding_predicate: "NONE", disposition: "transform_or_clearance_failed" });
                    continue;
                }
            }
        } else {
            match single_transform(input, &nominal_config, orientation.quaternion, combination.primary) {
                Ok(transform) => transform,
                Err(error) => {
                    if let Some(counters) = counters.as_deref_mut() {
                        counters.placement_failures += 1;
                    }
                    failures.push(PlacementFailure { slot_index, stage: "single_transform", reason: "transform_or_clearance_failed", failure_class: "TRANSFORM_CLEARANCE_FAILED", binding_predicate: "NONE", disposition: "transform_or_clearance_failed" });
                    continue;
                }
            }
        };
        if let Some(counters) = counters.as_deref_mut() {
            counters.placement_transforms += 1;
        }
        let mut coordinates: Vec<Vec3> = input
            .ligand_atoms
            .iter()
            .map(|atom| rotation.rotate(atom.position_angstrom).plus(translation))
            .collect();
        #[cfg(feature = "research-instrumentation")]
        {
            if config.anchor_radius_clearance {
            let primary_anchor = input.ligand_anchors[combination.primary.ligand_anchor_index];
            let primary_surface = input.surface_samples[combination.primary.surface_index];
            let normal = primary_surface
                .outward_normal
                .scale(1.0 / primary_surface.outward_normal.norm());
            let anchor_radius = input.ligand_atoms[primary_anchor.atom_index].vdw_radius_angstrom;
            let mut accepted = false;
            let mut point_pass_step: Option<u8> = None;
            let mut anchor_pass_step: Option<u8> = None;
            let mut clearance_pair_checks: u64 = 0;
            for step in 0..=30 {
                if step > 0 {
                    translation = translation.plus(normal.scale(0.05));
                    coordinates = input
                        .ligand_atoms
                        .iter()
                        .map(|atom| rotation.rotate(atom.position_angstrom).plus(translation))
                        .collect();
                }
                let point_min = input
                    .receptor_atoms
                    .iter()
                    .map(|atom| {
                        clearance_pair_checks += 1;
                        coordinates
                            .iter()
                            .map(|p| p.minus(atom.position_angstrom).norm() - atom.vdw_radius_angstrom)
                            .fold(f64::INFINITY, f64::min)
                    })
                    .fold(f64::INFINITY, f64::min);
                let anchor_min = input
                    .receptor_atoms
                    .iter()
                    .map(|atom| {
                        clearance_pair_checks += 1;
                        coordinates[primary_anchor.atom_index]
                            .minus(atom.position_angstrom)
                            .norm()
                            - atom.vdw_radius_angstrom
                            - anchor_radius
                    })
                    .fold(f64::INFINITY, f64::min);
                if point_min >= 0.1 { point_pass_step = point_pass_step.or(Some(step as u8)); }
                if anchor_min >= 0.1 { anchor_pass_step = anchor_pass_step.or(Some(step as u8)); }
                if point_min >= 0.1 && anchor_min >= 0.1 {
                    accepted = true;
                    break;
                }
            }
            if let Some(counters) = counters.as_deref_mut() {
                counters.placement_pair_checks += clearance_pair_checks;
            }
            if !accepted {
                let (failure_class, binding_predicate) = match (point_pass_step.is_some(), anchor_pass_step.is_some()) {
                    (false, false) => ("POINT_AND_ANCHOR_CLEARANCE_UNREACHABLE", "BOTH"),
                    (false, true) => ("POINT_CLEARANCE_UNREACHABLE_ANCHOR_OK", "POINT"),
                    (true, false) => ("ANCHOR_CLEARANCE_UNREACHABLE_POINT_OK", "ANCHOR"),
                    (true, true) => ("NONE_ACCEPTED", "NONE"),
                };
                if let Some(counters) = counters.as_deref_mut() {
                    counters.placement_failures += 1;
                }
                failures.push(PlacementFailure { slot_index, stage: "anchor_clearance", reason: "NoCompatibleAnchors", failure_class, binding_predicate, disposition: "placement_clearance_rejected" });
                continue;
            }
            } else if config.surface_clearance_recheck {
                // keep P3-A point correction path in surface_target; recompute nominal target
                // via the original transform so the existing behavior is unchanged.
            }
        }
        let alignment =
            anchor_alignment(input, rotation, combination.primary, combination.secondary)?;
        let primary_anchor = input.ligand_anchors[combination.primary.ligand_anchor_index];
        let primary_surface = input.surface_samples[combination.primary.surface_index];
        let secondary_anchor = combination
            .secondary
            .map(|pair| input.ligand_anchors[pair.ligand_anchor_index]);
        let secondary_surface = combination
            .secondary
            .map(|pair| input.surface_samples[pair.surface_index]);
        if let Some(counters) = counters.as_deref_mut() {
            counters.placement_successes += 1;
        }
        candidates.push(Candidate {
            slot_index,
            key: CandidateKey {
                orientation_index: orientation.orientation_index,
                primary_surface_id: primary_surface.id,
                primary_ligand_anchor_id: primary_anchor.id,
                secondary_surface_id: secondary_surface.map(|surface| surface.id),
                secondary_ligand_anchor_id: secondary_anchor.map(|anchor| anchor.id),
            },
            placement_mode,
            coordinates_angstrom: coordinates,
            anchor_alignment_cosine: alignment,
            anchor_fit_rmsd_angstrom: fit_rmsd,
            coarse_score: f64::INFINITY,
            detailed_score: f64::INFINITY,
            energy_kcal_per_mol: f64::INFINITY,
            minimum_receptor_gap_angstrom: None,
            #[cfg(feature = "research-instrumentation")]
            energy_terms: None,
        });
    }
    #[cfg(feature = "research-instrumentation")]
    if let Some(out) = manifest_out {
        *out = crate::allocation::manifest(input, combinations, &allocation_plan)?;
    }
    Ok((candidates, failures))
}

/// Centroid of the ligand atom set supplied to the search.
///
/// Arithmetic mean of the supplied ligand atoms. Synthetic fixtures supply
/// heavy atoms only; real-target callers must provide element metadata and the
/// explicit heavy mask through `SearchInput`.
#[cfg(feature = "research-instrumentation")]
#[allow(dead_code)]
pub(crate) fn ligand_centroid(input: &SearchInput) -> Vec3 {
    if input.ligand_atoms.is_empty() {
        return Vec3::new(0.0, 0.0, 0.0);
    }
    let n = input.ligand_atoms.len() as f64;
    let mut sum = Vec3::new(0.0, 0.0, 0.0);
    for atom in &input.ligand_atoms {
        sum.x += atom.position_angstrom.x;
        sum.y += atom.position_angstrom.y;
        sum.z += atom.position_angstrom.z;
    }
    Vec3::new(sum.x / n, sum.y / n, sum.z / n)
}

/// Common heavy-atom metadata validator. Absent metadata is compatible with
/// G0/G1/default inputs. Metadata that is supplied must be valid everywhere.
pub(crate) fn validate_centroid_metadata(input: &SearchInput) -> Result<(), SearchError> {
    if input.ligand_atomic_numbers.is_empty() {
        if input.centroid_atom_indices.is_some() {
            return Err(SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                "centroid_atom_indices requires ligand_atomic_numbers",
            ));
        }
        return Ok(());
    }
    if input.legacy_all_atom_centroid {
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "legacy_all_atom_centroid is only valid without atomic-number metadata",
        ));
    }
    if input.ligand_atomic_numbers.len() != input.ligand_atoms.len() {
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "ligand_atomic_numbers length must match ligand_atoms",
        ));
    }
    let mut heavy = Vec::new();
    for (index, &z) in input.ligand_atomic_numbers.iter().enumerate() {
        if !(1..=118).contains(&z) {
            return Err(SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                format!("ligand atomic number {z} is out of range"),
            ));
        }
        if z > 1 {
            heavy.push(index);
        }
    }
    if heavy.is_empty() {
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "ligand contains no heavy atoms",
        ));
    }
    let Some(mask) = input.centroid_atom_indices.as_deref() else {
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "G2 live allocation requires an explicit heavy-atom centroid mask",
        ));
    };
    if mask.is_empty() {
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "centroid_atom_indices must not be empty",
        ));
    }
    for pair in mask.windows(2) {
        if pair[1] <= pair[0] {
            return Err(SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                "centroid_atom_indices must be strictly increasing",
            ));
        }
    }
    if let Some(&value) = mask.last() {
        if value >= input.ligand_atoms.len() {
            return Err(SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                "centroid_atom_indices contains an out-of-range index",
            ));
        }
    }
    if mask != heavy.as_slice() {
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "centroid_atom_indices must equal the heavy-atom index set",
        ));
    }
    Ok(())
}

/// Centroid used by the G2 allocator. The mask lives on `SearchInput`; when
/// atomic numbers are present the mask must equal the derived heavy set exactly.
/// Hydrogens are never removed from any other stage.
#[cfg(feature = "research-instrumentation")]
pub(crate) fn ligand_centroid_for_input(input: &SearchInput) -> Result<Vec3, SearchError> {
    validate_centroid_metadata(input)?;
    if input.ligand_atomic_numbers.is_empty() {
        if input.legacy_all_atom_centroid {
            #[cfg(not(test))]
            {
                return Err(SearchError::new(
                    SearchErrorCode::InvalidConfiguration,
                    "legacy_all_atom_centroid is test-only replay authority and cannot be used by release G2",
                ));
            }
            return Ok(ligand_centroid(input));
        }
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "G2 live allocation requires explicit heavy-atom metadata (atomic numbers and centroid mask)",
        ));
    }
    let mask = input
        .centroid_atom_indices
        .as_deref()
        .expect("validated mask");
    let mut sum = Vec3::new(0.0, 0.0, 0.0);
    for &index in mask {
        let p = input.ligand_atoms[index].position_angstrom;
        sum = Vec3::new(sum.x + p.x, sum.y + p.y, sum.z + p.z);
    }
    let n = mask.len() as f64;
    Ok(Vec3::new(sum.x / n, sum.y / n, sum.z / n))
}

#[cfg(feature = "research-instrumentation")]
pub(crate) fn placement_geometry_export(
    input: &SearchInput,
    config: &SearchConfig,
    seed_heavy_centroid: Vec3,
    rotation: Quaternion,
    combination: &AnchorCombination,
) -> Result<(Vec3, Vec<Vec3>, String), SearchError> {
    let (rotation, translation, _) = match combination.secondary {
        Some(secondary) => dual_transform(input, config, rotation, combination.primary, secondary)?,
        None => single_transform(input, config, rotation, combination.primary)?,
    };
    Ok(placement_geometry_and_coordinates(
        input,
        seed_heavy_centroid,
        rotation,
        translation,
        combination,
    ))
}

#[cfg(feature = "research-instrumentation")]
pub(crate) fn placement_centroid_and_geometry(
    input: &SearchInput,
    config: &SearchConfig,
    seed_heavy_centroid: Vec3,
    rotation: Quaternion,
    combination: &AnchorCombination,
) -> Result<(Vec3, String), SearchError> {
    let (centroid, _coordinates, digest) =
        placement_geometry_export(input, config, seed_heavy_centroid, rotation, combination)?;
    Ok((centroid, digest))
}

/// Placement Core geometry export: exact heavy centroid, all-atom placed
/// coordinates, and the canonical pose digest. No evaluator, search, or
/// refinement is involved.
#[cfg(feature = "research-instrumentation")]
pub(crate) fn placement_geometry_and_coordinates(
    input: &SearchInput,
    seed_heavy_centroid: Vec3,
    rotation: Quaternion,
    translation: Vec3,
    combination: &AnchorCombination,
) -> (Vec3, Vec<Vec3>, String) {
    let centroid = rotation.rotate(seed_heavy_centroid).plus(translation);
    let mut body = String::from("pose-geometry-v1|");
    body.push_str(&crate::allocation::candidate_key_for(input, combination));
    body.push('|');
    body.push_str(&input.ligand_atoms.len().to_string());
    let mut coordinates = Vec::with_capacity(input.ligand_atoms.len());
    for atom in &input.ligand_atoms {
        let p = rotation.rotate(atom.position_angstrom).plus(translation);
        coordinates.push(p);
        body.push('|');
        body.push_str(&format!("{:.17e},{:.17e},{:.17e}", p.x, p.y, p.z));
    }
    (centroid, coordinates, crate::allocation::sha256_hex(body.as_bytes()))
}

pub(crate) fn placement_centroid(
    input: &SearchInput,
    config: &SearchConfig,
    seed_heavy_centroid: Vec3,
    rotation: Quaternion,
    combination: &AnchorCombination,
) -> Result<Vec3, SearchError> {
    let (rotation, translation, _) = match combination.secondary {
        Some(secondary) => {
            dual_transform(input, config, rotation, combination.primary, secondary)?
        }
        None => single_transform(input, config, rotation, combination.primary)?,
    };
    Ok(rotation.rotate(seed_heavy_centroid).plus(translation))
}

fn single_transform(
    input: &SearchInput,
    config: &SearchConfig,
    rotation: Quaternion,
    pair: AnchorPair,
) -> Result<(Quaternion, Vec3, f64), SearchError> {
    let source = ligand_anchor_position(input, pair);
    let target = surface_target(input, config, pair)?;
    let translation = target.minus(rotation.rotate(source));
    Ok((rotation, translation, 0.0))
}

/// Resolve the paired placement targets. Product builds keep the nominal
/// uniform-offset targets; the research flag switches both endpoints to the
/// per-sample clearance field (O24 Scope D S2A, rule R4).
fn dual_targets(
    input: &SearchInput,
    config: &SearchConfig,
    primary: AnchorPair,
    secondary: AnchorPair,
) -> Result<(Vec3, Vec3), SearchError> {
    #[cfg(feature = "research-instrumentation")]
    if config.per_sample_target_geometry {
        return match crate::anchors::per_sample_dual_target(input, config, primary, secondary) {
            Ok(target) => Ok((target.primary, target.secondary)),
            Err(status) => Err(SearchError::new(
                SearchErrorCode::NoCompatibleAnchors,
                format!(
                    "per-sample target resolution failed with {}",
                    status.label()
                ),
            )),
        };
    }
    Ok((
        surface_target(input, config, primary)?,
        surface_target(input, config, secondary)?,
    ))
}

fn dual_transform(
    input: &SearchInput,
    config: &SearchConfig,
    low_discrepancy_rotation: Quaternion,
    primary: AnchorPair,
    secondary: AnchorPair,
) -> Result<(Quaternion, Vec3, f64), SearchError> {
    let source_primary = ligand_anchor_position(input, primary);
    let source_secondary = ligand_anchor_position(input, secondary);
    let (target_primary, target_secondary) = dual_targets(input, config, primary, secondary)?;
    let source_delta = source_secondary.minus(source_primary);
    let target_delta = target_secondary.minus(target_primary);
    let correction =
        Quaternion::between(low_discrepancy_rotation.rotate(source_delta), target_delta)?;
    let rotation = correction.multiply(low_discrepancy_rotation)?;
    let primary_translation = target_primary.minus(rotation.rotate(source_primary));
    let secondary_translation = target_secondary.minus(rotation.rotate(source_secondary));
    let translation = primary_translation.plus(secondary_translation).scale(0.5);
    let primary_residual = rotation
        .rotate(source_primary)
        .plus(translation)
        .minus(target_primary)
        .norm();
    let secondary_residual = rotation
        .rotate(source_secondary)
        .plus(translation)
        .minus(target_secondary)
        .norm();
    let fit_rmsd =
        ((primary_residual * primary_residual + secondary_residual * secondary_residual) * 0.5)
            .sqrt();
    Ok((rotation, translation, fit_rmsd))
}

fn anchor_alignment(
    input: &SearchInput,
    rotation: Quaternion,
    primary: AnchorPair,
    secondary: Option<AnchorPair>,
) -> Result<f64, SearchError> {
    let mut total = pair_alignment(input, rotation, primary)?;
    let mut count = 1.0;
    if let Some(pair) = secondary {
        total += pair_alignment(input, rotation, pair)?;
        count += 1.0;
    }
    Ok((total / count).clamp(-1.0, 1.0))
}

fn pair_alignment(
    input: &SearchInput,
    rotation: Quaternion,
    pair: AnchorPair,
) -> Result<f64, SearchError> {
    let anchor = input.ligand_anchors[pair.ligand_anchor_index];
    let surface = input.surface_samples[pair.surface_index];
    let anchor_direction = anchor.direction.normalized("ligand anchor direction")?;
    let normal = surface
        .outward_normal
        .normalized("surface outward normal")?;
    Ok(rotation
        .rotate(anchor_direction)
        .dot(normal.scale(-1.0))
        .clamp(-1.0, 1.0))
}

#[cfg(all(test, feature = "research-instrumentation"))]
mod forward_centroid_tests {
    use super::*;
    use crate::allocation::AllocationEntry;
    use crate::model::{
        AnchorId, AnchorKind, LigandAnchor, LigandAtom,
        PlacementMode, ReceptorAtom, SurfaceId, SurfaceSample,
    };
    use crate::anchors::{AnchorCombination, AnchorPair};
    use crate::{Quaternion, Vec3};

    fn demo_input() -> SearchInput {
        SearchInput {
            legacy_all_atom_centroid: true,
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            source_seed: [3u8; 32],
            ligand_atoms: vec![
                LigandAtom { position_angstrom: Vec3::new(0.0, 0.0, 0.0), vdw_radius_angstrom: 1.7, epsilon_kcal_per_mol: 0.2, charge_elementary: 0.0 },
                LigandAtom { position_angstrom: Vec3::new(1.4, 0.0, 0.0), vdw_radius_angstrom: 1.7, epsilon_kcal_per_mol: 0.2, charge_elementary: 0.0 },
            ],
            ligand_anchors: vec![LigandAnchor { id: AnchorId(0), atom_index: 0, direction: Vec3::new(1.0, 0.0, 0.0), kind: AnchorKind::HydrogenBondAcceptor }],
            surface_samples: vec![SurfaceSample { id: SurfaceId(0), position_angstrom: Vec3::new(8.0, 1.0, 0.5), outward_normal: Vec3::new(-1.0, 0.0, 0.0), anchor_kind: AnchorKind::HydrogenBondAcceptor }],
            receptor_atoms: vec![ReceptorAtom { position_angstrom: Vec3::new(10.0, 0.0, 0.0), vdw_radius_angstrom: 1.7, epsilon_kcal_per_mol: 0.2, charge_elementary: 0.0 }],
        }
    }

    fn centroid(points: &[Vec3]) -> Vec3 {
        let n = points.len() as f64;
        let mut sum = Vec3::new(0.0, 0.0, 0.0);
        for p in points { sum.x += p.x; sum.y += p.y; sum.z += p.z; }
        Vec3::new(sum.x / n, sum.y / n, sum.z / n)
    }


    fn bound_snapshot(
        input: &SearchInput,
        config: &SearchConfig,
        orientation_values: &[Orientation],
        combinations: &[AnchorCombination],
        rows: &[(usize, usize, u8)],
    ) -> (std::path::PathBuf, String) {
        let seed = crate::surface::ligand_centroid_for_input(input).unwrap();
        let mut payload_rows = Vec::new();
        let mut manifest_rows = Vec::new();
        for (oi, ci, st) in rows {
            let (exact, geometry) = placement_centroid_and_geometry(
                input,
                config,
                seed,
                orientation_values[*oi].quaternion,
                &combinations[*ci],
            )
            .unwrap();
            let key = crate::allocation::candidate_key_for(input, &combinations[*ci]);
            payload_rows.push(format!(
                "{oi} {ci} {st} -1 {:.12} {:.12} {:.12} {key} {geometry}",
                exact.x, exact.y, exact.z
            ));
            manifest_rows.push(format!("{oi} {ci} {key} {geometry}"));
        }
        let payload = payload_rows.join("\n");
        let digest = crate::allocation::sha256_hex(payload.as_bytes());
        let geometry_manifest = crate::allocation::sha256_hex(
            format!("pose-geometry-manifest-v1\n{}", manifest_rows.join("\n")).as_bytes(),
        );
        // Tests use a fixed canonical ConstraintSpace identity; the production
        // loader rejects labels such as UNBOUND.
        const TEST_CS_IDENTITY: &str =
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
        std::env::set_var("B3G_CS_IDENTITY", TEST_CS_IDENTITY);
        let mut identity =
            crate::allocation::expected_snapshot_identity(input, config, combinations).unwrap();
        identity.constraintspace_sha256 = TEST_CS_IDENTITY.to_string();
        let text = format!(
            "snapshot_version 3\nidentity_input {}\nidentity_config {}\nidentity_universe {}\nidentity_centroid {}\nidentity_constraintspace {}\ngeometry_manifest_sha256 {geometry_manifest}\ndigest {digest}\n{payload}\n",
            identity.search_input_sha256,
            identity.search_config_sha256,
            identity.candidate_universe_sha256,
            identity.centroid_definition_sha256,
            identity.constraintspace_sha256
        );
        let path = std::env::temp_dir().join(format!("b3g_bound_{}", &digest[..12]));
        std::fs::write(&path, text).unwrap();
        let provider = crate::allocation::SnapshotProvider::load_bound(
            path.to_str().unwrap(),
            &identity,
        )
        .unwrap();
        std::env::set_var("B3G_GEOMETRY_MANIFEST", &geometry_manifest);
        std::env::set_var(
            "B3G_SNAPSHOT_DIGEST",
            provider.integrity().snapshot_digest,
        );
        (path, digest)
    }


    #[test]
    fn p0_mixed_hydrogen_centroid_uses_heavy_subset_for_single_and_dual() {
        let mut input = demo_input();
        input.legacy_all_atom_centroid = false;
        input.ligand_atomic_numbers = vec![6, 1];
        input.centroid_atom_indices = Some(vec![0]);
        let heavy = ligand_centroid_for_input(&input).unwrap();
        let all = ligand_centroid(&input);
        assert!((heavy.minus(all)).norm() > 1.0e-9);

        let config = SearchConfig { orientation_count: 1, ..SearchConfig::default() };
        let rotation = Quaternion::new(0.2, 0.0, 0.0, 0.9797958971132712);
        let primary = AnchorPair { ligand_anchor_index: 0, surface_index: 0 };
        let single = AnchorCombination { primary, secondary: None };
        let (r, t, _) = single_transform(&input, &config, rotation, primary).expect("single transform");
        let expected = r.rotate(heavy).plus(t);
        let actual = placement_centroid(&input, &config, heavy, rotation, &single).unwrap();
        assert!((actual.minus(expected)).norm() < 1.0e-12);

        input.ligand_anchors.push(LigandAnchor {
            id: AnchorId(1),
            atom_index: 1,
            direction: Vec3::new(0.0, 1.0, 0.0),
            kind: AnchorKind::HydrogenBondDonor,
        });
        input.surface_samples.push(SurfaceSample {
            id: SurfaceId(1),
            position_angstrom: Vec3::new(6.0, 2.0, 0.0),
            outward_normal: Vec3::new(-1.0, 0.0, 0.0),
            anchor_kind: AnchorKind::HydrogenBondDonor,
        });
        let secondary = AnchorPair { ligand_anchor_index: 1, surface_index: 1 };
        let dual = AnchorCombination { primary, secondary: Some(secondary) };
        let (r, t, _) = dual_transform(&input, &config, rotation, primary, secondary).unwrap();
        let expected = r.rotate(heavy).plus(t);
        let actual = placement_centroid(&input, &config, heavy, rotation, &dual).unwrap();
        assert!((actual.minus(expected)).norm() < 1.0e-12);
    }

    #[test]
    #[ignore = "synthetic end-to-end integration; run explicitly with --test-threads=1"]
    fn s28_g2_synthetic_search_manifest_binds_snapshot() {
        let mut input = demo_input();
        input.surface_samples = (0..12)
            .map(|i| SurfaceSample {
                id: SurfaceId(i),
                position_angstrom: Vec3::new(8.0 + i as f64 * 0.2, 1.0, 0.5),
                outward_normal: Vec3::new(-1.0, 0.0, 0.0),
                anchor_kind: AnchorKind::HydrogenBondDonor,
            })
            .collect();
        let config = SearchConfig {
            orientation_count: 2,
            generated_candidate_limit: 24,
            coarse_keep: 24,
            refinement_keep: 24,
            top_k: 5,
            refinement_steps: 1,
            ..SearchConfig::default()
        };
        let combinations =
            crate::anchors::compatible_combinations(&input, &config).unwrap().combinations;
        assert_eq!(combinations.len(), 12);
        let orientation_values = crate::orientations(input.source_seed, 2).unwrap();
        let mut rows = Vec::new();
        let mut feasible = 0usize;
        for oi in 0..2usize {
            for ci in 0..12usize {
                let st = if (oi + ci) % 3 == 0 { 0u8 } else { 2u8 };
                if st == 0 { feasible += 1; }
                rows.push((oi, ci, st));
            }
        }
        let (path, digest) = bound_snapshot(&input, &config, &orientation_values, &combinations, &rows);
        std::env::set_var("B3G_SNAPSHOT_PATH", &path);
        std::env::set_var("B3G_ALLOCATION_POLICY", "G2_F1_MIXED");
        let result = crate::search::search_short_range(&input, &config, crate::ShortRangeConfig::default()).unwrap();
        std::env::remove_var("B3G_SNAPSHOT_PATH");
        std::env::remove_var("B3G_ALLOCATION_POLICY");
        let manifest = &result.allocation_manifest;
        assert_eq!(manifest.len(), 24);
        assert!(manifest.iter().all(|e| e.position_kind == "EXACT_CENTROID"));
        assert!(manifest.iter().all(|e| e.provider_digest == digest));
        assert!(manifest.iter().any(|e| e.allocation_source == "F1_SELECTED"), "F1 must select feasible rows");
        assert!(
            manifest
                .iter()
                .filter(|e| e.allocation_source == "F1_SELECTED")
                .all(|e| e.region == crate::allocation::RegionStatus::Feasible),
            "F1_SELECTED must be a subset of the FEASIBLE region"
        );
        assert!(feasible > 0);
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn i01c_manifest_records_queried_centroid_not_surface_proxy() {
        let input = demo_input();
        let config = SearchConfig {
            orientation_count: 1,
            generated_candidate_limit: 1,
            coarse_keep: 64,
            refinement_keep: 64,
            top_k: 10,
            ..SearchConfig::default()
        };
        let rotation = Quaternion::new(0.2, 0.0, 0.0, 0.9797958971132712);
        let pair = AnchorPair { ligand_anchor_index: 0, surface_index: 0 };
        let proxy = input.surface_samples[0].position_angstrom;
        let orientations = [Orientation { orientation_index: 0, raw_sequence_index: 0, quaternion: rotation }];
        let combinations = [AnchorCombination { primary: pair, secondary: None }];
        let (path, _digest) = bound_snapshot(&input, &config, &orientations, &combinations, &[(0, 0, 0)]);
        std::env::set_var("B3G_SNAPSHOT_PATH", &path);
        std::env::set_var("B3G_ALLOCATION_POLICY", "G2_F1_MIXED");
        let mut entries: Vec<AllocationEntry> = Vec::new();
        let (shots, _failures) = place_candidates(
            &input,
            &config,
            &orientations,
            &combinations,
            PlacementMode::SingleAnchorFallback,
            Some(&mut entries),
        )
        .unwrap();
        std::env::remove_var("B3G_SNAPSHOT_PATH");
        std::env::remove_var("B3G_ALLOCATION_POLICY");
        let _ = std::fs::remove_file(path);

        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].position_kind, "EXACT_CENTROID");
        let actual = centroid(&shots[0].coordinates_angstrom);
        let queried = entries[0].query_position.expect("queried slot");
        let error = (queried.minus(actual)).norm();
        assert!(error <= 1e-6, "manifest query position must be the candidate centroid, error {error}");
        let proxy_distance = (queried.minus(proxy)).norm();
        assert!(proxy_distance > 1e-6, "exact centroid must not collapse to the surface proxy");
        assert_eq!(entries[0].region, crate::allocation::RegionStatus::Feasible);
    }

    #[test]
    fn i01d_every_queried_slot_matches_its_shot_centroid() {
        let mut input = demo_input();
        input.ligand_anchors.push(LigandAnchor {
            id: AnchorId(1),
            atom_index: 1,
            direction: Vec3::new(0.0, 1.0, 0.0),
            kind: AnchorKind::HydrogenBondDonor,
        });
        input.surface_samples.push(SurfaceSample {
            id: SurfaceId(1),
            position_angstrom: Vec3::new(9.0, 2.0, 0.5),
            outward_normal: Vec3::new(-1.0, 0.0, 0.0),
            anchor_kind: AnchorKind::HydrogenBondDonor,
        });
        let config = SearchConfig {
            orientation_count: 2,
            generated_candidate_limit: 4,
            coarse_keep: 64,
            refinement_keep: 64,
            top_k: 10,
            ..SearchConfig::default()
        };
        let rotations = [
            Quaternion::new(0.2, 0.0, 0.0, 0.9797958971132712),
            Quaternion::new(0.0, 0.3, 0.0, 0.9539392014169457),
        ];
        let orientations: Vec<Orientation> = rotations
            .iter()
            .enumerate()
            .map(|(i, q)| Orientation { orientation_index: i as u32, raw_sequence_index: i as u64, quaternion: *q })
            .collect();
        let combinations = [
            AnchorCombination {
                primary: AnchorPair { ligand_anchor_index: 0, surface_index: 0 },
                secondary: None,
            },
            AnchorCombination {
                primary: AnchorPair { ligand_anchor_index: 0, surface_index: 0 },
                secondary: Some(AnchorPair { ligand_anchor_index: 1, surface_index: 1 }),
            },
        ];
        let rows: Vec<(usize, usize, u8)> =
            (0..orientations.len()).flat_map(|oi| (0..combinations.len()).map(move |ci| (oi, ci, 0u8))).collect();
        let (path, _digest) = bound_snapshot(&input, &config, &orientations, &combinations, &rows);
        std::env::set_var("B3G_SNAPSHOT_PATH", &path);
        std::env::set_var("B3G_ALLOCATION_POLICY", "G2_F1_MIXED");

        let mut entries: Vec<AllocationEntry> = Vec::new();
        let (shots, _failures) = place_candidates(
            &input,
            &config,
            &orientations,
            &combinations,
            PlacementMode::SingleAnchorFallback,
            Some(&mut entries),
        )
        .unwrap();
        std::env::remove_var("B3G_SNAPSHOT_PATH");
        std::env::remove_var("B3G_ALLOCATION_POLICY");
        let _ = std::fs::remove_file(path);

        assert_eq!(shots.len(), 4);
        assert_eq!(entries.len(), 4);
        for (entry, shot) in entries.iter().zip(shots.iter()) {
            assert_eq!(entry.position_kind, "EXACT_CENTROID");
            let actual = centroid(&shot.coordinates_angstrom);
            let error = (entry.query_position.expect("queried slot").minus(actual)).norm();
            assert!(error <= 1e-6, "slot {} centroid error {error}", entry.slot_index);
            assert_eq!(entry.region, crate::allocation::RegionStatus::Feasible);
        }
        // At least one dual-anchor candidate must exercise dual_transform.
        assert!(entries.iter().any(|e| e.combination_index == 1));
    }

    #[test]
    fn r3_g0_policy_does_not_load_a_snapshot() {
        let input = demo_input();
        let config = SearchConfig {
            orientation_count: 1,
            generated_candidate_limit: 1,
            ..SearchConfig::default()
        };
        std::env::set_var("B3G_SNAPSHOT_PATH", "/nonexistent/b3g/snapshot.txt");
        std::env::set_var("B3G_ALLOCATION_POLICY", "G0");
        let orientations = [Orientation {
            orientation_index: 0,
            raw_sequence_index: 0,
            quaternion: Quaternion::new(0.2, 0.0, 0.0, 0.9797958971132712),
        }];
        let combinations = [AnchorCombination {
            primary: AnchorPair {
                ligand_anchor_index: 0,
                surface_index: 0,
            },
            secondary: None,
        }];
        let mut entries: Vec<AllocationEntry> = Vec::new();
        let (shots, _failures) = place_candidates(
            &input,
            &config,
            &orientations,
            &combinations,
            PlacementMode::SingleAnchorFallback,
            Some(&mut entries),
        )
        .unwrap();
        std::env::remove_var("B3G_SNAPSHOT_PATH");
        std::env::remove_var("B3G_ALLOCATION_POLICY");
        assert_eq!(shots.len(), 1);
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].position_kind, "NOT_QUERIED");
        assert_eq!(entries[0].query_position, None);
    }

    #[test]
    fn i01b_forward_transform_centroid_matches_shot() {
        let input = demo_input();
        let config = SearchConfig { orientation_count: 1, generated_candidate_limit: 1, coarse_keep: 64, refinement_keep: 64, top_k: 10, ..SearchConfig::default() };
        let rotation = Quaternion::new(0.2, 0.0, 0.0, 0.9797958971132712);
        let pair = AnchorPair { ligand_anchor_index: 0, surface_index: 0 };
        let (_, translation, _) = single_transform(&input, &config, rotation, pair).expect("single transform");
        let seed = input.ligand_atoms.iter().map(|a| a.position_angstrom).collect::<Vec<_>>();
        let predicted = rotation.rotate(centroid(&seed)).plus(translation);

        let orientations = [Orientation { orientation_index: 0, raw_sequence_index: 0, quaternion: rotation }];
        let combinations = [AnchorCombination { primary: pair, secondary: None }];
        let mut entries: Vec<AllocationEntry> = Vec::new();
        let (shots, _failures) = place_candidates(&input, &config, &orientations, &combinations, PlacementMode::SingleAnchorFallback, Some(&mut entries)).unwrap();
        assert_eq!(shots.len(), 1);
        let actual = centroid(&shots[0].coordinates_angstrom);
        let error = (predicted.minus(actual)).norm();
        assert!(error <= 1e-6, "forward centroid error {error}");
        assert_eq!(entries.len(), 1);
        // With the default G0 policy no provider query happens; the manifest
        // must not fabricate a coordinate for a baseline row.
        assert_eq!(entries[0].position_kind, "NOT_QUERIED");
        assert_eq!(entries[0].query_position, None);
    }
}
