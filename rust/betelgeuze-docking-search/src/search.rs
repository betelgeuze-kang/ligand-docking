use std::collections::BTreeSet;

use crate::anchors::compatible_combinations;
use crate::cluster::cluster_and_top_k;
use crate::identity::{
    allocation_sha256, candidate_rows_sha256, input_sha256, orientation_sha256, poses_sha256,
};
use crate::model::{
    CandidateReason, CandidateRow, CandidateStatus, EnergyForceEvaluator, SearchConfig,
    SearchInput, SearchResult, MAX_CANDIDATE_COORDINATES, MAX_EVALUATION_DETAIL_BYTES,
    MAX_GENERATED_CANDIDATES, MAX_LEDGER_PAYLOAD_BYTES, MAX_LIGAND_ANCHORS, MAX_LIGAND_ATOMS,
    MAX_ORIENTATIONS, MAX_PAIR_EVALUATIONS, MAX_RECEPTOR_ATOMS, MAX_REFINEMENT_STEPS,
    MAX_SURFACE_SAMPLES, MAX_TOP_K,
};
use crate::prune::{coarse_select, detailed_select};
use crate::receipt::SearchReceipt;
#[cfg(not(feature = "research-instrumentation"))]
use crate::refine::refine_candidate;
#[cfg(feature = "research-instrumentation")]
use crate::model::RefinementObservation;
#[cfg(feature = "research-instrumentation")]
use crate::refine::refine_candidate_recorded;
#[cfg(feature = "research-instrumentation")]
use crate::refine::refine_candidate_backtracking_recorded;
#[cfg(feature = "research-instrumentation")]
use crate::trajectory::{NoopRecorder, Trajectory};
use crate::short_range::{ShortRangeConfig, ShortRangeEvaluator};
use crate::so3::orientations;
use crate::surface::place_candidates;
use crate::validity::physical_validity;
use crate::{SearchError, SearchErrorCode, SEARCH_RECEIPT_SCHEMA_ID};

const CUSTOM_EVALUATOR_ID: &str = "betelgeuze.caller_supplied_energy_force_evaluator/1";
const SHORT_RANGE_EVALUATOR_ID: &str = "betelgeuze_short_range_analytic/1.0.0";

/// Execute the full pipeline with a caller-supplied product-owned evaluator.
/// Geometry-only candidate generation: placement and anchor combinations only.
/// Never constructs an evaluator and never calls coarse/detailed scoring.
#[derive(Clone, Debug, PartialEq)]
pub struct GeometryCandidate {
    pub slot_index: usize,
    pub key: crate::model::CandidateKey,
    pub placement_mode: crate::model::PlacementMode,
    pub coordinates_angstrom: Vec<crate::Vec3>,
    pub anchor_fit_rmsd_angstrom: f64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct GeometryFailure {
    pub slot_index: usize,
    pub stage: &'static str,
    pub reason: &'static str,
}

pub fn generate_geometry_candidates(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<Vec<GeometryCandidate>, SearchError> {
    generate_geometry_candidates_with_ledger(input, config).map(|(candidates, _)| candidates)
}

pub fn generate_geometry_candidates_with_ledger(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<(Vec<GeometryCandidate>, Vec<GeometryFailure>), SearchError> {
    validate_config(config)?;
    validate_input(input, config)?;
    let orientation_values = orientations(input.source_seed, config.orientation_count)?;
    let combination_set = compatible_combinations(input, config)?;
    let (candidates, failures) = place_candidates(
        input,
        config,
        &orientation_values,
        &combination_set.combinations,
        combination_set.placement_mode,
        #[cfg(feature = "research-instrumentation")]
        Some(&mut Vec::new()),
    )?;
    let candidates = candidates
        .into_iter()
        .map(|c| GeometryCandidate {
            slot_index: c.slot_index,
            key: c.key,
            placement_mode: c.placement_mode,
            coordinates_angstrom: c.coordinates_angstrom,
            anchor_fit_rmsd_angstrom: c.anchor_fit_rmsd_angstrom,
        })
        .collect();
    let failures = failures
        .into_iter()
        .map(|f| GeometryFailure { slot_index: f.slot_index, stage: f.stage, reason: f.reason })
        .collect();
    Ok((candidates, failures))
}

pub fn search<E: EnergyForceEvaluator>(
    input: &SearchInput,
    config: &SearchConfig,
    evaluator: &mut E,
) -> Result<SearchResult, SearchError> {
    search_with_evaluator_identity(input, config, evaluator, CUSTOM_EVALUATOR_ID, [0; 32])
}

/// Execute the product path with the built-in deterministic short-range model.
pub fn search_short_range(
    input: &SearchInput,
    config: &SearchConfig,
    short_range_config: ShortRangeConfig,
) -> Result<SearchResult, SearchError> {
    let evaluator_config_sha256 = short_range_config.canonical_sha256();
    let mut evaluator = ShortRangeEvaluator::from_input(input, short_range_config)?;
    search_with_evaluator_identity(
        input,
        config,
        &mut evaluator,
        SHORT_RANGE_EVALUATOR_ID,
        evaluator_config_sha256,
    )
}

/// Execute the default product path with frozen built-in short-range defaults.
pub fn search_default(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<SearchResult, SearchError> {
    search_short_range(input, config, ShortRangeConfig::default())
}

/// Execute the built-in short-range path with a caller-supplied short-range
/// configuration and capture an opt-in research trajectory sidecar.
#[cfg(feature = "research-instrumentation")]
pub fn search_short_range_with_trajectory(
    input: &SearchInput,
    config: &SearchConfig,
    short_range_config: ShortRangeConfig,
) -> Result<SearchResult, SearchError> {
    if let Some(reason) = Trajectory::admission_error(input, config) {
        return Err(SearchError::new(SearchErrorCode::InvalidConfiguration, reason));
    }
    let evaluator_config_sha256 = short_range_config.canonical_sha256();
    let mut evaluator = ShortRangeEvaluator::from_input(input, short_range_config)?;
    let mut trajectory = Trajectory::default();
    let mut result = search_with_evaluator_identity_inner(
        input,
        config,
        &mut evaluator,
        SHORT_RANGE_EVALUATOR_ID,
        evaluator_config_sha256,
        Some(&mut trajectory),
    )?;
    trajectory.finalize();
    result.trajectory = Some(Box::new(trajectory));
    Ok(result)
}

/// Execute the default path and capture an opt-in research trajectory sidecar.
#[cfg(feature = "research-instrumentation")]
pub fn search_default_with_trajectory(
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<SearchResult, SearchError> {
    if let Some(reason) = Trajectory::admission_error(input, config) {
        return Err(SearchError::new(SearchErrorCode::InvalidConfiguration, reason));
    }
    let mut trajectory = Trajectory::default();
    let evaluator_config_sha256 = ShortRangeConfig::default().canonical_sha256();
    let mut evaluator = ShortRangeEvaluator::from_input(input, ShortRangeConfig::default())?;
    let mut result = search_with_evaluator_identity_inner(
        input,
        config,
        &mut evaluator,
        SHORT_RANGE_EVALUATOR_ID,
        evaluator_config_sha256,
        Some(&mut trajectory),
    )?;
    trajectory.finalize();
    result.trajectory = Some(Box::new(trajectory));
    Ok(result)
}

fn search_with_evaluator_identity<E: EnergyForceEvaluator>(
    input: &SearchInput,
    config: &SearchConfig,
    evaluator: &mut E,
    evaluator_id: &'static str,
    evaluator_config_sha256: [u8; 32],
) -> Result<SearchResult, SearchError> {
    #[cfg(feature = "research-instrumentation")]
    {
        return search_with_evaluator_identity_inner(
            input,
            config,
            evaluator,
            evaluator_id,
            evaluator_config_sha256,
            None,
        );
    }
    #[cfg(not(feature = "research-instrumentation"))]
    {
        search_with_evaluator_identity_inner(
            input,
            config,
            evaluator,
            evaluator_id,
            evaluator_config_sha256,
        )
    }
}

fn search_with_evaluator_identity_inner<E: EnergyForceEvaluator>(
    input: &SearchInput,
    config: &SearchConfig,
    evaluator: &mut E,
    evaluator_id: &'static str,
    evaluator_config_sha256: [u8; 32],
    #[cfg(feature = "research-instrumentation")] mut trajectory: Option<&mut Trajectory>,
) -> Result<SearchResult, SearchError> {
    validate_config(config)?;
    validate_input(input, config)?;

    let orientation_values = orientations(input.source_seed, config.orientation_count)?;
    let combination_set = compatible_combinations(input, config)?;
    let possible_candidate_slot_count = u64::try_from(orientation_values.len())
        .ok()
        .and_then(|orientation_count| {
            u64::try_from(combination_set.combinations.len())
                .ok()
                .and_then(|combination_count| orientation_count.checked_mul(combination_count))
        })
        .ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "possible candidate slot count overflowed",
            )
        })?;
    let prospective_allocated_count = usize::try_from(possible_candidate_slot_count)
        .unwrap_or(usize::MAX)
        .min(config.generated_candidate_limit);
    validate_composite_budget(input, config, prospective_allocated_count)?;
    #[cfg(feature = "research-instrumentation")]
    let mut allocation_manifest: Vec<crate::allocation::AllocationEntry> = Vec::new();
    #[cfg(feature = "research-instrumentation")]
    let (mut candidates, _failures) = place_candidates(
        input,
        config,
        &orientation_values,
        &combination_set.combinations,
        combination_set.placement_mode,
        Some(&mut allocation_manifest),
    )?;
    #[cfg(not(feature = "research-instrumentation"))]
    let (mut candidates, _failures) = place_candidates(
        input,
        config,
        &orientation_values,
        &combination_set.combinations,
        combination_set.placement_mode,
    )?;
    let allocated_candidate_slot_count = candidates.len();
    let used_anchor_combination_count = candidates
        .iter()
        .map(|candidate| {
            (
                candidate.key.primary_surface_id,
                candidate.key.primary_ligand_anchor_id,
                candidate.key.secondary_surface_id,
                candidate.key.secondary_ligand_anchor_id,
            )
        })
        .collect::<BTreeSet<_>>()
        .len();
    let allocation_identity = allocation_sha256(&candidates);
    let orientation_identity = orientation_sha256(&orientation_values);
    let mut metadata = vec![CandidateMetadata::default(); candidates.len()];

    let coarse_indices = coarse_select(&mut candidates, input, config)?;
    let coarse_kept_count = coarse_indices.len();
    let mut coarse_mask = vec![false; candidates.len()];
    for &index in &coarse_indices {
        coarse_mask[index] = true;
    }
    for (index, entry) in metadata.iter_mut().enumerate() {
        if !coarse_mask[index] {
            entry.status = Some(CandidateStatus::CoarsePruned);
            entry.reason = Some(CandidateReason::CoarseBudget);
        }
    }

    let refinement_indices = detailed_select(&mut candidates, &coarse_indices, input, config)?;
    let refinement_selected_count = refinement_indices.len();
    let mut refinement_mask = vec![false; candidates.len()];
    for &index in &refinement_indices {
        refinement_mask[index] = true;
    }
    for &index in &coarse_indices {
        if !refinement_mask[index] {
            metadata[index].status = Some(CandidateStatus::DetailedPruned);
            metadata[index].reason = Some(CandidateReason::DetailedBudget);
        }
    }

    let mut evaluator_call_count = 0usize;
    let mut evaluator_failed_count = 0usize;
    let mut non_finite_failed_count = 0usize;
    let mut refinement_succeeded_indices = Vec::with_capacity(refinement_indices.len());
    #[cfg(feature = "research-instrumentation")]
    let mut refinement_observations: Vec<RefinementObservation> =
        Vec::with_capacity(refinement_indices.len());
    for &index in &refinement_indices {
        #[cfg(feature = "research-instrumentation")]
        let outcome = {
            let slot_index = candidates[index].slot_index;
            let placement_mode = candidates[index].placement_mode as u32;
            let pre = candidates[index].coordinates_angstrom.clone();
            let outcome = if let Some(recorder) = trajectory.as_deref_mut() {
                match config.refinement_policy {
                    crate::model::RefinementPolicy::LegacyUnconditional => {
                        refine_candidate_recorded(&mut candidates[index], config, evaluator, recorder)
                    }
                    crate::model::RefinementPolicy::MonotoneBacktracking => {
                        refine_candidate_backtracking_recorded(
                            &mut candidates[index],
                            config,
                            evaluator,
                            crate::backtracking::BacktrackingPolicy::default(),
                            recorder,
                        )
                    }
                }
            } else {
                let mut recorder = NoopRecorder;
                match config.refinement_policy {
                    crate::model::RefinementPolicy::LegacyUnconditional => {
                        refine_candidate_recorded(&mut candidates[index], config, evaluator, &mut recorder)
                    }
                    crate::model::RefinementPolicy::MonotoneBacktracking => {
                        refine_candidate_backtracking_recorded(
                            &mut candidates[index],
                            config,
                            evaluator,
                            crate::backtracking::BacktrackingPolicy::default(),
                            &mut recorder,
                        )
                    }
                }
            };
            let to_arrays = |positions: &[crate::Vec3]| {
                positions.iter().map(|p| [p.x, p.y, p.z]).collect::<Vec<[f64; 3]>>()
            };
            refinement_observations.push(RefinementObservation {
                slot_index,
                placement_mode,
                pre_coordinates_angstrom: to_arrays(&pre),
                post_coordinates_angstrom: to_arrays(&candidates[index].coordinates_angstrom),
                evaluator_calls: outcome.evaluator_calls,
                energy_kcal_per_mol: candidates[index]
                    .energy_kcal_per_mol
                    .is_finite()
                    .then_some(candidates[index].energy_kcal_per_mol),
                error: outcome.error.as_ref().map(|error| format!("{error:?}")),
            });
            crate::refine::RefinementOutcome { evaluator_calls: outcome.evaluator_calls, error: outcome.error, ..Default::default() }
        };
        #[cfg(not(feature = "research-instrumentation"))]
        let outcome = refine_candidate(&mut candidates[index], config, evaluator);
        evaluator_call_count = evaluator_call_count
            .checked_add(outcome.evaluator_calls)
            .ok_or_else(|| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "evaluator call count overflowed",
                )
            })?;
        if let Some(error) = outcome.error {
            metadata[index].status = Some(CandidateStatus::RefinementFailed);
            metadata[index].detail = Some(bounded_evaluation_detail(error.detail()));
            if error.code() == SearchErrorCode::Evaluator {
                evaluator_failed_count += 1;
                metadata[index].reason = Some(CandidateReason::EvaluatorFailure);
            } else {
                non_finite_failed_count += 1;
                metadata[index].reason = Some(CandidateReason::NonFiniteEvaluation);
            }
        } else {
            refinement_succeeded_indices.push(index);
        }
    }

    let mut valid_indices = Vec::with_capacity(refinement_succeeded_indices.len());
    let mut rejected_non_finite = 0usize;
    let mut rejected_out_of_bounds = 0usize;
    let mut rejected_self_overlap = 0usize;
    let mut rejected_receptor_clash = 0usize;
    for index in refinement_succeeded_indices.iter().copied() {
        match physical_validity(&candidates[index], input, config) {
            Ok(minimum_gap) => {
                candidates[index].minimum_receptor_gap_angstrom = minimum_gap;
                metadata[index].physically_valid = Some(true);
                valid_indices.push(index);
            }
            Err(reason) => {
                metadata[index].status = Some(CandidateStatus::PhysicalRejected);
                metadata[index].reason = Some(reason);
                metadata[index].physically_valid = Some(false);
                match reason {
                    CandidateReason::NonFiniteCoordinate => rejected_non_finite += 1,
                    CandidateReason::CoordinateOutOfBounds => rejected_out_of_bounds += 1,
                    CandidateReason::LigandSelfOverlap => rejected_self_overlap += 1,
                    CandidateReason::ReceptorClash => rejected_receptor_clash += 1,
                    _ => {
                        return Err(SearchError::new(
                            SearchErrorCode::InternalInvariant,
                            "physical validity returned a non-physical reason",
                        ));
                    }
                }
            }
        }
    }

    let cluster_outcome = cluster_and_top_k(
        &candidates,
        &valid_indices,
        config.cluster_rmsd_angstrom,
        config.top_k,
    );
    for assignment in &cluster_outcome.assignments {
        let entry = &mut metadata[assignment.candidate_index];
        entry.cluster_id = Some(assignment.cluster_id);
        entry.final_rank = assignment.final_rank;
        if let Some(rank) = assignment.final_rank {
            entry.status = Some(CandidateStatus::TopK);
            entry.reason = None;
            entry.final_rank = Some(rank);
        } else if assignment.representative {
            entry.status = Some(CandidateStatus::ClusterRepresentative);
            entry.reason = Some(CandidateReason::TopKBudget);
        } else {
            entry.status = Some(CandidateStatus::ClusterMember);
            entry.reason = Some(CandidateReason::ClusteredIntoRepresentative);
        }
    }

    let mut candidate_rows = Vec::with_capacity(candidates.len());
    for (candidate, metadata) in candidates.into_iter().zip(metadata) {
        let status = metadata.status.ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::InternalInvariant,
                format!(
                    "candidate slot {} has no terminal ledger status",
                    candidate.slot_index
                ),
            )
        })?;
        candidate_rows.push(CandidateRow {
            slot_index: candidate.slot_index,
            key: candidate.key,
            placement_mode: candidate.placement_mode,
            status,
            reason: metadata.reason,
            detail: metadata.detail,
            coordinates_angstrom: candidate.coordinates_angstrom,
            anchor_fit_rmsd_angstrom: candidate.anchor_fit_rmsd_angstrom,
            coarse_score: candidate
                .coarse_score
                .is_finite()
                .then_some(candidate.coarse_score),
            detailed_score: candidate
                .detailed_score
                .is_finite()
                .then_some(candidate.detailed_score),
            energy_kcal_per_mol: candidate
                .energy_kcal_per_mol
                .is_finite()
                .then_some(candidate.energy_kcal_per_mol),
            physically_valid: metadata.physically_valid,
            minimum_receptor_gap_angstrom: candidate.minimum_receptor_gap_angstrom,
            cluster_id: metadata.cluster_id,
            final_rank: metadata.final_rank,
            #[cfg(feature = "research-instrumentation")]
            energy_terms: candidate.energy_terms,
            #[cfg(feature = "research-instrumentation")]
            energy_terms_version: candidate
                .energy_terms
                .map(|_| crate::short_range::ENERGY_TERMS_VERSION),
        });
    }
    if candidate_rows
        .iter()
        .enumerate()
        .any(|(index, row)| row.slot_index != index)
    {
        return Err(SearchError::new(
            SearchErrorCode::InternalInvariant,
            "candidate ledger slot indices are not contiguous",
        ));
    }
    let candidate_rows_identity = candidate_rows_sha256(&candidate_rows);
    let poses_identity = poses_sha256(&cluster_outcome.poses);
    #[cfg(feature = "research-instrumentation")]
    let (per_candidate_calls, refinement_policy) = match config.refinement_policy {
        crate::model::RefinementPolicy::LegacyUnconditional => (config.refinement_steps + 1, "legacy"),
        crate::model::RefinementPolicy::MonotoneBacktracking => (
            crate::backtracking::BacktrackingPolicy::default().maximum_evaluator_calls(),
            "monotone_backtracking",
        ),
    };
    #[cfg(not(feature = "research-instrumentation"))]
    let (per_candidate_calls, refinement_policy) = (config.refinement_steps + 1, "legacy");
    let maximum_evaluator_call_count = refinement_selected_count
        .checked_mul(per_candidate_calls)
        .ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "maximum evaluator call count overflowed",
            )
        })?;
    let mut receipt = SearchReceipt {
        schema_id: SEARCH_RECEIPT_SCHEMA_ID,
        evaluator_id,
        evaluator_config_sha256,
        config_sha256: config.canonical_sha256(),
        input_sha256: input_sha256(input),
        result_independent_allocation: true,
        placement_mode: combination_set.placement_mode,
        requested_orientation_count: config.orientation_count,
        accepted_orientation_count: orientation_values.len(),
        raw_orientation_attempt_count: orientation_values
            .last()
            .map_or(0, |orientation| orientation.raw_sequence_index + 1),
        compatible_single_anchor_pair_count: combination_set.compatible_single_pair_count,
        compatible_dual_anchor_combination_count: combination_set.compatible_dual_combination_count,
        used_anchor_combination_count,
        possible_candidate_slot_count,
        generated_candidate_limit: config.generated_candidate_limit,
        allocated_candidate_slot_count,
        allocation_sha256: allocation_identity,
        orientation_sha256: orientation_identity,
        candidate_rows_sha256: candidate_rows_identity,
        poses_sha256: poses_identity,
        coarse_keep_budget: config.coarse_keep,
        coarse_kept_count,
        refinement_keep_budget: config.refinement_keep,
        refinement_selected_count,
        refinement_steps_per_candidate: config.refinement_steps,
        refinement_policy,
        refinement_succeeded_count: refinement_succeeded_indices.len(),
        refinement_evaluator_failed_count: evaluator_failed_count,
        refinement_non_finite_failed_count: non_finite_failed_count,
        evaluator_call_count,
        maximum_evaluator_call_count,
        physical_valid_count: valid_indices.len(),
        rejected_non_finite_coordinate_count: rejected_non_finite,
        rejected_coordinate_out_of_bounds_count: rejected_out_of_bounds,
        rejected_ligand_self_overlap_count: rejected_self_overlap,
        rejected_receptor_clash_count: rejected_receptor_clash,
        cluster_count: cluster_outcome.cluster_count,
        top_k_budget: config.top_k,
        returned_pose_count: cluster_outcome.poses.len(),
        receipt_sha256: [0; 32],
    };
    receipt.seal();
    receipt.validate()?;
    #[cfg(feature = "research-instrumentation")]
    let energy_terms_receipt =
        crate::identity::energy_terms_receipt(&candidate_rows, config.export_energy_terms);
    Ok(SearchResult {
        candidate_rows,
        poses: cluster_outcome.poses,
        receipt,
        #[cfg(feature = "research-instrumentation")]
        refinement_observations,
        #[cfg(feature = "research-instrumentation")]
        allocation_manifest,
        #[cfg(feature = "research-instrumentation")]
        trajectory: None,
        #[cfg(feature = "research-instrumentation")]
        energy_terms_receipt,
    })
}

#[derive(Clone, Debug, Default)]
struct CandidateMetadata {
    status: Option<CandidateStatus>,
    reason: Option<CandidateReason>,
    detail: Option<String>,
    physically_valid: Option<bool>,
    cluster_id: Option<usize>,
    final_rank: Option<usize>,
}

fn validate_config(config: &SearchConfig) -> Result<(), SearchError> {
    if config.orientation_count == 0 || config.orientation_count > MAX_ORIENTATIONS {
        return invalid_config("orientation_count is outside its bounded range");
    }
    if config.generated_candidate_limit == 0
        || config.generated_candidate_limit > MAX_GENERATED_CANDIDATES
    {
        return invalid_config("generated_candidate_limit is outside its bounded range");
    }
    if config.coarse_keep == 0 || config.coarse_keep > config.generated_candidate_limit {
        return invalid_config("coarse_keep must be within the generated candidate budget");
    }
    if config.refinement_keep == 0 || config.refinement_keep > config.coarse_keep {
        return invalid_config("refinement_keep must be within the coarse budget");
    }
    if config.top_k == 0 || config.top_k > config.refinement_keep || config.top_k > MAX_TOP_K {
        return invalid_config("top_k must be within the refinement budget and hard cap");
    }
    if config.refinement_steps > MAX_REFINEMENT_STEPS {
        return invalid_config("refinement_steps exceeds its hard cap");
    }
    validate_nonnegative_finite(
        config.placement_clearance_angstrom,
        "placement_clearance_angstrom",
    )?;
    if config.placement_clearance_angstrom > 10_000.0 {
        return invalid_config("placement_clearance_angstrom exceeds 10000");
    }
    if !config.dual_anchor_distance_tolerance_angstrom.is_finite()
        || !(1.0e-6..=10.0).contains(&config.dual_anchor_distance_tolerance_angstrom)
    {
        return invalid_config("dual_anchor_distance_tolerance_angstrom must be within [1e-6, 10]");
    }
    validate_nonnegative_finite(config.coarse_clash_weight, "coarse_clash_weight")?;
    if config.coarse_clash_weight > 1.0e12 {
        return invalid_config("coarse_clash_weight exceeds 1e12");
    }
    validate_nonnegative_finite(
        config.translation_step_angstrom2_per_kcal,
        "translation_step_angstrom2_per_kcal",
    )?;
    validate_nonnegative_finite(config.rotation_step_per_torque, "rotation_step_per_torque")?;
    if config.translation_step_angstrom2_per_kcal > 1.0e6 || config.rotation_step_per_torque > 1.0e6
    {
        return invalid_config("local refinement coefficients exceed 1e6");
    }
    for (value, label) in [
        (
            config.maximum_translation_step_angstrom,
            "maximum_translation_step_angstrom",
        ),
        (
            config.maximum_rotation_step_radians,
            "maximum_rotation_step_radians",
        ),
        (
            config.maximum_absolute_coordinate_angstrom,
            "maximum_absolute_coordinate_angstrom",
        ),
        (
            config.minimum_ligand_atom_distance_angstrom,
            "minimum_ligand_atom_distance_angstrom",
        ),
        (config.cluster_rmsd_angstrom, "cluster_rmsd_angstrom"),
    ] {
        if !value.is_finite() || value <= 0.0 {
            return invalid_config(&format!("{label} must be finite and positive"));
        }
    }
    if config.maximum_translation_step_angstrom > 10_000.0
        || config.maximum_rotation_step_radians > core::f64::consts::PI
        || config.maximum_absolute_coordinate_angstrom > 1.0e9
        || config.minimum_ligand_atom_distance_angstrom > 100.0
        || config.cluster_rmsd_angstrom > 10_000.0
    {
        return invalid_config("one or more numeric configuration values exceed hard limits");
    }
    if !config.minimum_receptor_clearance_scale.is_finite()
        || !(0.0..=1.0).contains(&config.minimum_receptor_clearance_scale)
        || config.minimum_receptor_clearance_scale == 0.0
    {
        return invalid_config("minimum_receptor_clearance_scale must be within (0, 1]");
    }
    Ok(())
}

fn validate_input(input: &SearchInput, config: &SearchConfig) -> Result<(), SearchError> {
    crate::surface::validate_centroid_metadata(input)?;
    if input.ligand_atoms.is_empty() {
        return Err(SearchError::new(
            SearchErrorCode::EmptyLigand,
            "ligand must contain at least one atom",
        ));
    }
    if input.ligand_atoms.len() > MAX_LIGAND_ATOMS {
        return too_many("ligand atoms", MAX_LIGAND_ATOMS);
    }
    if input.ligand_anchors.is_empty() {
        return Err(SearchError::new(
            SearchErrorCode::MissingLigandAnchor,
            "ligand must contain at least one typed anchor",
        ));
    }
    if input.ligand_anchors.len() > MAX_LIGAND_ANCHORS {
        return too_many("ligand anchors", MAX_LIGAND_ANCHORS);
    }
    if input.receptor_atoms.len() > MAX_RECEPTOR_ATOMS {
        return too_many("receptor atoms", MAX_RECEPTOR_ATOMS);
    }
    if input.surface_samples.is_empty() {
        return Err(SearchError::new(
            SearchErrorCode::EmptySurface,
            "receptor must contain at least one surface sample",
        ));
    }
    if input.surface_samples.len() > MAX_SURFACE_SAMPLES {
        return too_many("surface samples", MAX_SURFACE_SAMPLES);
    }
    for (index, atom) in input.ligand_atoms.iter().enumerate() {
        validate_position(
            atom.position_angstrom,
            &format!("ligand atom {index}"),
            config.maximum_absolute_coordinate_angstrom,
        )?;
        validate_radius(atom.vdw_radius_angstrom, &format!("ligand atom {index}"))?;
        validate_atom_parameters(
            atom.epsilon_kcal_per_mol,
            atom.charge_elementary,
            &format!("ligand atom {index}"),
        )?;
    }
    for (index, atom) in input.receptor_atoms.iter().enumerate() {
        validate_position(
            atom.position_angstrom,
            &format!("receptor atom {index}"),
            config.maximum_absolute_coordinate_angstrom,
        )?;
        validate_radius(atom.vdw_radius_angstrom, &format!("receptor atom {index}"))?;
        validate_atom_parameters(
            atom.epsilon_kcal_per_mol,
            atom.charge_elementary,
            &format!("receptor atom {index}"),
        )?;
    }
    let mut anchor_ids = BTreeSet::new();
    for (index, anchor) in input.ligand_anchors.iter().enumerate() {
        if anchor.atom_index >= input.ligand_atoms.len() {
            return Err(SearchError::new(
                SearchErrorCode::AtomIndexOutOfRange,
                format!("ligand anchor {index} atom index is out of range"),
            ));
        }
        anchor.direction.normalized("ligand anchor direction")?;
        if !anchor_ids.insert(anchor.id) {
            return Err(SearchError::new(
                SearchErrorCode::DuplicateIdentifier,
                format!("ligand anchor id {} is duplicated", anchor.id.0),
            ));
        }
    }
    let mut surface_ids = BTreeSet::new();
    for (index, surface) in input.surface_samples.iter().enumerate() {
        validate_position(
            surface.position_angstrom,
            &format!("surface sample {index}"),
            config.maximum_absolute_coordinate_angstrom,
        )?;
        surface
            .outward_normal
            .normalized("surface outward normal")?;
        if !surface_ids.insert(surface.id) {
            return Err(SearchError::new(
                SearchErrorCode::DuplicateIdentifier,
                format!("surface id {} is duplicated", surface.id.0),
            ));
        }
    }
    Ok(())
}

fn validate_composite_budget(
    input: &SearchInput,
    config: &SearchConfig,
    allocated_candidate_count: usize,
) -> Result<(), SearchError> {
    let ligand_count = input.ligand_atoms.len();
    let receptor_count = input.receptor_atoms.len();
    let candidate_coordinates = checked_product(&[allocated_candidate_count, ligand_count])?;
    if candidate_coordinates > MAX_CANDIDATE_COORDINATES {
        return Err(SearchError::new(
            SearchErrorCode::CompositeWorkLimit,
            format!(
                "candidate coordinate count {candidate_coordinates} exceeds {MAX_CANDIDATE_COORDINATES}"
            ),
        ));
    }
    let coarse_count = config.coarse_keep.min(allocated_candidate_count);
    let refinement_count = config.refinement_keep.min(coarse_count);
    let coordinate_bytes = checked_product(&[candidate_coordinates, size_of::<crate::Vec3>()])?;
    let row_metadata_bytes = checked_product(&[allocated_candidate_count, 256])?;
    let maximum_detail_bytes = checked_product(&[refinement_count, MAX_EVALUATION_DETAIL_BYTES])?;
    let maximum_pose_bytes = checked_product(&[
        config.top_k.min(refinement_count),
        ligand_count,
        size_of::<crate::Vec3>(),
    ])?;
    let ledger_payload_bytes = coordinate_bytes
        .checked_add(row_metadata_bytes)
        .and_then(|value| value.checked_add(maximum_detail_bytes))
        .and_then(|value| value.checked_add(maximum_pose_bytes))
        .ok_or_else(allocation_overflow)?;
    if ledger_payload_bytes > MAX_LEDGER_PAYLOAD_BYTES {
        return Err(SearchError::new(
            SearchErrorCode::CompositeWorkLimit,
            format!(
                "conservative ledger payload {ledger_payload_bytes} bytes exceeds {MAX_LEDGER_PAYLOAD_BYTES}"
            ),
        ));
    }
    let ligand_receptor_pairs = checked_product(&[ligand_count, receptor_count])?;
    let ligand_shape_pairs = checked_product(&[ligand_count, ligand_count.saturating_sub(1)])? / 2;
    let evaluator_pairs_per_call = ligand_receptor_pairs
        .checked_add(ligand_shape_pairs)
        .ok_or_else(allocation_overflow)?;
    let evaluator_calls = checked_product(&[refinement_count, config.refinement_steps + 1])?;
    let work_rows = [
        candidate_coordinates,
        checked_product(&[allocated_candidate_count, receptor_count])?,
        checked_product(&[coarse_count, ligand_receptor_pairs])?,
        checked_product(&[refinement_count, ligand_receptor_pairs])?,
        checked_product(&[refinement_count, ligand_shape_pairs])?,
        checked_product(&[evaluator_calls, evaluator_pairs_per_call])?,
    ];
    let total_pair_evaluations = work_rows.into_iter().try_fold(0usize, |total, value| {
        total.checked_add(value).ok_or_else(allocation_overflow)
    })?;
    if total_pair_evaluations > MAX_PAIR_EVALUATIONS {
        return Err(SearchError::new(
            SearchErrorCode::CompositeWorkLimit,
            format!(
                "conservative pair-evaluation budget {total_pair_evaluations} exceeds {MAX_PAIR_EVALUATIONS}"
            ),
        ));
    }
    Ok(())
}

fn checked_product(values: &[usize]) -> Result<usize, SearchError> {
    values.iter().try_fold(1usize, |product, value| {
        product.checked_mul(*value).ok_or_else(allocation_overflow)
    })
}

fn allocation_overflow() -> SearchError {
    SearchError::new(
        SearchErrorCode::AllocationOverflow,
        "composite search work calculation overflowed",
    )
}

fn bounded_evaluation_detail(detail: &str) -> String {
    if detail.len() <= MAX_EVALUATION_DETAIL_BYTES {
        return detail.to_owned();
    }
    let mut end = MAX_EVALUATION_DETAIL_BYTES;
    while !detail.is_char_boundary(end) {
        end -= 1;
    }
    detail[..end].to_owned()
}

fn validate_position(
    position: crate::Vec3,
    label: &str,
    maximum_absolute_coordinate: f64,
) -> Result<(), SearchError> {
    if !position.is_finite() {
        return Err(SearchError::new(
            SearchErrorCode::NonFiniteInput,
            format!("{label} position must contain only finite coordinates"),
        ));
    }
    if position.x.abs() > maximum_absolute_coordinate
        || position.y.abs() > maximum_absolute_coordinate
        || position.z.abs() > maximum_absolute_coordinate
    {
        return Err(SearchError::new(
            SearchErrorCode::NonFiniteInput,
            format!("{label} position exceeds maximum_absolute_coordinate_angstrom"),
        ));
    }
    Ok(())
}

fn validate_radius(radius: f64, label: &str) -> Result<(), SearchError> {
    if radius.is_finite() && (0.0..=100.0).contains(&radius) && radius != 0.0 {
        Ok(())
    } else {
        Err(SearchError::new(
            SearchErrorCode::InvalidRadius,
            format!("{label} radius must be finite and within (0, 100] angstrom"),
        ))
    }
}

fn validate_atom_parameters(
    epsilon_kcal_per_mol: f64,
    charge_elementary: f64,
    label: &str,
) -> Result<(), SearchError> {
    if !epsilon_kcal_per_mol.is_finite()
        || !(0.0..=1_000.0).contains(&epsilon_kcal_per_mol)
        || !charge_elementary.is_finite()
        || !(-16.0..=16.0).contains(&charge_elementary)
    {
        return Err(SearchError::new(
            SearchErrorCode::InvalidAtomParameter,
            format!(
                "{label} epsilon must be within [0, 1000] kcal/mol and charge within [-16, 16] e"
            ),
        ));
    }
    Ok(())
}

fn validate_nonnegative_finite(value: f64, label: &str) -> Result<(), SearchError> {
    if value.is_finite() && value >= 0.0 {
        Ok(())
    } else {
        invalid_config(&format!("{label} must be finite and non-negative"))
    }
}

fn invalid_config<T>(detail: &str) -> Result<T, SearchError> {
    Err(SearchError::new(
        SearchErrorCode::InvalidConfiguration,
        detail,
    ))
}

fn too_many<T>(label: &str, maximum: usize) -> Result<T, SearchError> {
    Err(SearchError::new(
        SearchErrorCode::TooManyItems,
        format!("{label} exceed the cap of {maximum}"),
    ))
}

/// Research-only selection snapshot and FC02 terminal evidence for the A2/A3
/// evidence lane.
///
/// The module is compiled and exported only under `research-instrumentation`;
/// no production build can link or import any item below.
#[cfg(feature = "research-instrumentation")]
mod selection_api {
    use std::collections::BTreeMap;
    use std::fs::{File, OpenOptions};
    use std::io::{Read, Write};
    use std::path::{Path, PathBuf};
    use std::sync::atomic::{AtomicU8, AtomicU64, Ordering};
    use std::sync::Arc;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[cfg(unix)]
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
    #[cfg(any(target_os = "linux", target_os = "android"))]
    use std::os::unix::io::AsRawFd;

    // Approved amendment A1: `rustix` is used only for the safe wrappers of
    // `openat`, `linkat`, `unlinkat` and `renameat2(RENAME_NOREPLACE)`. Everything
    // else in this module stays on `std`, and no `unsafe` block is introduced.
    #[cfg(any(target_os = "linux", target_os = "android"))]
    use rustix::fs::{
        linkat, openat, renameat_with, statat, unlinkat, AtFlags, FileType, Mode, OFlags,
        RenameFlags,
    };
    #[cfg(any(target_os = "linux", target_os = "android"))]
    use rustix::io::Errno;

    use super::*;
    use crate::model::{CandidateKey, PlacementMode};
    use crate::prune::{
        coarse_select_instrumented, detailed_select_instrumented, SelectionCap, SelectionCounters,
    };
    use crate::surface::{place_candidates_instrumented, Candidate};
    use crate::{SearchError, SearchErrorCode, Vec3};

    /// Identifier of the A2 selection payload surface. Kept stable for A2 callers.
    pub const SELECTION_SCHEMA_ID: &str = "betelgeuze.docking_selection/1.0.0-a2";
    /// Identifier of the merged A2 selection evidence surface.
    pub const SELECTION_EVIDENCE_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_evidence/1.0.0-a2-merged";
    /// Identifier of the merged canonical metadata document.
    pub const SELECTION_METADATA_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_metadata/1.0.0-a2-merged";
    /// Identifier of the merged canonical run ledger document.
    pub const SELECTION_LEDGER_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_ledger/1.0.0-a2-merged";
    /// Identifier of the merged receipt document family.
    pub const SELECTION_RECEIPT_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_receipt/1.0.0-a2-merged";
    /// Identifier of the merged canonical envelope document.
    pub const SELECTION_ENVELOPE_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_envelope/1.0.0-a2-merged";
    /// Identifier of the merged failure ledger entry document.
    pub const SELECTION_FAILURE_LEDGER_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_failure_ledger/1.0.0-a2-merged";
    /// Identifier of the merged external append-only failure event log.
    pub const SELECTION_EXTERNAL_LOG_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_failure_events/1.0.0-a2-merged";
    /// Frozen receipt schema version carried inside every canonical receipt.
    pub const SELECTION_RECEIPT_SCHEMA_VERSION: &str = "o24.r2.selection_receipt.v1";
    /// Frozen G0 source-closure digest pinned by the signed A2 admission.
    pub const G0_SOURCE_CLOSURE_SHA256: &str =
        "0637893dfd200150187cbbf1e612ad01c8ccf8eaaf566365405334745064d938";
    /// Number of files behind [`G0_SOURCE_CLOSURE_SHA256`].
    pub const G0_SOURCE_CLOSURE_FILE_COUNT: usize = 29;
    /// Environment variable used by the Python bridge when no explicit root is passed.
    pub const SELECTION_EVIDENCE_ROOT_ENV: &str = "BETELGEUZE_SELECTION_EVIDENCE_ROOT";
    /// Pinned selector slot count for the A2 selection-only lane.
    pub const SELECTION_SLOT_COUNT: usize = 64;
    /// Pinned ligand atom count for the A2 selection-only lane.
    pub const SELECTION_PINNED_LIGAND_ATOMS: usize = 48;
    /// Pinned receptor atom count for the A2 selection-only lane.
    pub const SELECTION_PINNED_RECEPTOR_ATOMS: usize = 648;

    const METADATA_DOMAIN: &str = "o24.r2.selection_metadata.v1";
    const COORDINATES_DOMAIN: &str = "o24.r2.selection_coordinates.v1";
    const IDENTITY_DOMAIN: &str = "o24.r2.identity_keys.v1";
    const INDICES_DOMAIN: &str = "o24.r2.native_indices.v1";
    const SCORES_DOMAIN: &str = "o24.r2.selection_scores.v1";
    const SIGNAL_METADATA_DOMAIN: &str = "o24.r2.signal_metadata.v1";
    const SLOT_INDICES_DOMAIN: &str = "o24.r2.slot_indices.v1";
    const LEDGER_DOMAIN: &str = "o24.r2.selection_ledger.v1";
    const RECEIPT_DOMAIN: &str = "o24.r2.selection_receipt.v1";
    const ENVELOPE_DOMAIN: &str = "o24.r2.selection_envelope.v1";
    const MANIFEST_DOMAIN: &str = "o24.r2.selection_manifest.v1";

    const METADATA_SCHEMA: &str = SELECTION_METADATA_SCHEMA_ID;
    const LEDGER_SCHEMA: &str = SELECTION_LEDGER_SCHEMA_ID;
    const ENVELOPE_SCHEMA: &str = SELECTION_ENVELOPE_SCHEMA_ID;
    const TERMINAL_STATUS_SUCCESS: &str = "SUCCESS";
    const RECEIPT_KIND_SUCCESS: &str = "SUCCESS_RECEIPT";

    const PARTIAL_SNAPSHOT_MAGIC: &[u8] = b"O24R2MERGEDPARTIALSNAPSHOT\0";
    const PARTIAL_SNAPSHOT_COUNTER_COUNT: usize = 11;
    const PARTIAL_SNAPSHOT_HEADER_LEN: usize = PARTIAL_SNAPSHOT_MAGIC.len()
        + 4  // version
        + 4  // terminal status
        + 4  // stage
        + 3  // selection_only, stop_before_refinement, success_input
        + 32 * 4  // admission token, source seed, input digest, config digest
        + 1  // flags
        + 8 * PARTIAL_SNAPSHOT_COUNTER_COUNT
        + 8; // slot count
    const PARTIAL_SNAPSHOT_VERSION: u32 = 1;
    const MAX_CANONICAL_JSON_DEPTH: usize = 8;

    /// File name of the single terminal commit marker inside a run directory.
    ///
    /// The marker is created last, with `create_new` semantics, after every
    /// other run file is durable. A run directory without this file is never a
    /// success: it is either in flight or interrupted, and readers must treat it
    /// as `INCOMPLETE`.
    const TERMINAL_COMMIT_FILE: &str = "terminal-commit.json";
    /// Identifier of the terminal commit marker document.
    const TERMINAL_COMMIT_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_terminal_commit/1.0.0-a2-merged";
    const TERMINAL_COMMIT_DOMAIN: &str = "o24.r2.selection_terminal_commit.v1";
    /// Storage state written by recovery when a run never reached its terminal
    /// commit. `INCOMPLETE` is a storage state, not an API terminal status.
    const INCOMPLETE_TERMINAL_STATUS: &str = "INCOMPLETE";

    const RUN_FILE_PARTIAL: &str = "partial-snapshot.bin";
    const RUN_FILE_METADATA: &str = "metadata.json";
    const RUN_FILE_LEDGER: &str = "ledger.json";
    const RUN_FILE_RECEIPT: &str = "receipt.json";
    const RUN_FILE_ENVELOPE: &str = "envelope.json";
    const RUN_FILE_FAILURE_LEDGER: &str = "failure-ledger.jsonl";
    /// Subdirectory of the runs directory that holds not-yet-published runs.
    const STAGING_DIRECTORY_NAME: &str = ".staging";
    /// File name of the append-only external failure event log.
    const EXTERNAL_LOG_FILE: &str = "failure-events.jsonl";
    /// A run directory younger than this is assumed to belong to an in-flight
    /// writer, so the startup recovery sweep leaves it alone.
    const RECOVERY_GRACE_SECONDS: u64 = 300;
    /// Directory under the evidence root that holds per-token writer locks.
    const LOCK_DIRECTORY_NAME: &str = "locks";
    /// Owner record inside a lock directory; flat `key=value` lines so reading
    /// a lock never depends on the canonical JSON validator.
    const LOCK_OWNER_FILE: &str = "owner";
    /// Schema identifier of a writer-lock owner record.
    const LOCK_SCHEMA_ID: &str = "o24.r2.selection_writer_lock/1.0.0";
    /// Prefix of the transient directory that serialises stale-lock reclaim.
    const RECLAIM_DIRECTORY_PREFIX: &str = ".reclaim-";
    /// Lock name of the shared external event log append.
    const EXTERNAL_LOG_LOCK_NAME: &str = "log.lock";
    /// Temporary prefix of the terminal commit marker before its hard link.
    const TERMINAL_COMMIT_TEMPORARY_PREFIX: &str = "terminal-commit.json.tmp-";

    // ACD2 (transaction contract 1.1): the immutable event payload, the
    // versioned terminal marker that binds its digest, and the immutable token
    // claim that lives outside the run directory. The legacy 1.0.0 marker keeps
    // parsing so runs written before the claim file never re-enter selection.
    /// File name of the immutable external event payload.
    ///
    /// Every external event field that is known before the terminal marker
    /// exists is persisted here, so the payload never contains the marker digest
    /// or the `event_id` derived from it. The marker binds its digest, and the
    /// external line is derived from the same fields afterwards.
    const RUN_FILE_EVENT_PAYLOAD: &str = "event-payload.json";
    /// Identifier of the immutable event payload document.
    pub const SELECTION_EVENT_PAYLOAD_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_event_payload/1.1.0-acd2";
    const EVENT_PAYLOAD_SCHEMA: &str = SELECTION_EVENT_PAYLOAD_SCHEMA_ID;
    const EVENT_PAYLOAD_DOMAIN: &str = "o24.r2.selection_event_payload.v1.1";
    /// Identifier of the versioned (10-field) terminal commit marker.
    pub const SELECTION_TERMINAL_COMMIT_V2_SCHEMA_ID: &str =
        "betelgeuze.docking_selection_terminal_commit/1.1.0-acd2";
    const TERMINAL_COMMIT_V2_SCHEMA: &str = SELECTION_TERMINAL_COMMIT_V2_SCHEMA_ID;
    const TERMINAL_COMMIT_V2_DOMAIN: &str = "o24.r2.selection_terminal_commit.v1.1";
    /// Suffix of the immutable per-token claim file under `runs/locks/`.
    const CLAIM_FILE_SUFFIX: &str = ".claim.json";
    /// Identifier of the immutable token claim document.
    pub const SELECTION_CLAIM_SCHEMA_ID: &str = "o24.r2.selection_token_claim/1.1.0-acd2";
    const CLAIM_SCHEMA: &str = SELECTION_CLAIM_SCHEMA_ID;
    const CLAIM_DOMAIN: &str = "o24.r2.selection_token_claim.v1.1";
    /// Public marker: terminal evidence exists but cannot be verified. It is
    /// never downgraded to `INCOMPLETE`, success, or a restart.
    pub const SELECTION_COMMIT_STATE_UNKNOWN: &str = "COMMIT_STATE_UNKNOWN";
    /// Public marker: a verified terminal commit already exists for the token,
    /// so no claim was written and no run was restarted.
    pub const SELECTION_ALREADY_COMMITTED: &str = "ALREADY_COMMITTED";
    /// Suffix of the kernel-`flock` ownership file under `runs/locks/`.
    const LOCK_FILE_SUFFIX: &str = ".flock";
    /// Domain separation of the approval digest bound into every token claim.
    const CLAIM_APPROVAL_DOMAIN: &str = "o24.r2.selection_claim_approval.v1.1";
    /// The transaction contract identity every claim binds by digest.
    pub const SELECTION_TRANSACTION_CONTRACT_ID: &str =
        "o24.r2.selection_transaction_contract/1.1.0-acd2";

    /// Public marker: a no-replace publication found an existing entry.
    pub const SELECTION_EVIDENCE_CONFLICT: &str = "EVIDENCE_CONFLICT";
    /// Public marker: the admission token is held by a live owner.
    pub const SELECTION_BLOCKED_ACTIVE_OWNER: &str = "BLOCKED_ACTIVE_OWNER";
    /// Public marker: a stale lock was recovered; the token is never reused.
    pub const SELECTION_RECOVERED_INCOMPLETE: &str = "RECOVERED_INCOMPLETE";

    // `O_NOFOLLOW`/`O_DIRECTORY` numeric values are identical on every Linux
    // architecture (asm-generic fcntl). They are declared locally so the A2
    // lane adds no dependency; other platforms fall back to the portable flags
    // and document the residual race in DURABILITY-P0-STATIC-REVIEW.md.
    #[cfg(any(target_os = "linux", target_os = "android"))]
    const SELECTION_O_NOFOLLOW: i32 = 0o400_000;
    #[cfg(any(target_os = "linux", target_os = "android"))]
    const SELECTION_O_DIRECTORY: i32 = 0o200_000;
    #[cfg(all(unix, not(any(target_os = "linux", target_os = "android"))))]
    const SELECTION_O_NOFOLLOW: i32 = 0;
    #[cfg(all(unix, not(any(target_os = "linux", target_os = "android"))))]
    const SELECTION_O_DIRECTORY: i32 = 0;

    const TERMINAL_COMMIT_FIELDS: &[&str] = &[
        "schema",
        "domain",
        "admission_token_sha256",
        "terminal_status",
        "evidence_complete",
        "receipt_sha256",
        "ledger_sha256",
        "envelope_sha256",
        "created_at",
    ];
    const TERMINAL_COMMIT_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::HexDigest,
        FieldKind::Text,
        FieldKind::Bool,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::Text,
    ];

    /// ACD2 marker: the legacy nine fields plus the nullable event payload
    /// digest. It is a superset of the legacy schema, so a 1.0.0 marker is read
    /// by the legacy field set and is never rejected for missing the new field.
    const TERMINAL_COMMIT_V2_FIELDS: &[&str] = &[
        "schema",
        "domain",
        "admission_token_sha256",
        "terminal_status",
        "evidence_complete",
        "receipt_sha256",
        "ledger_sha256",
        "envelope_sha256",
        "event_payload_sha256",
        "created_at",
    ];
    const TERMINAL_COMMIT_V2_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::HexDigest,
        FieldKind::Text,
        FieldKind::Bool,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::Text,
    ];

    /// Fields of the immutable external event payload. The payload deliberately
    /// stops before `terminal_commit_sha256` and `event_id`: both are derived
    /// from the marker, and the marker is written after the payload.
    const EVENT_PAYLOAD_FIELDS: &[&str] = &[
        "event",
        "schema_id",
        "terminal_status",
        "admission_token_sha256",
        "source_seed",
        "run_directory",
        "failed_at_stage",
        "error_code",
        "error_message",
        "partial_snapshot_sha256",
        "ledger_payload_sha256",
        "ledger_document_sha256",
        "receipt_sha256",
        "failure_reason",
        "created_at",
    ];
    const EVENT_PAYLOAD_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::NullableText,
        FieldKind::NullableText,
        FieldKind::NullableText,
        FieldKind::NullableText,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableText,
        FieldKind::Text,
    ];

    /// Fields of the immutable token claim. It is written under `runs/locks/`,
    /// outside the run directory, and binds the token to the run directory it
    /// consumed.
    const CLAIM_FIELDS: &[&str] = &[
        "schema",
        "domain",
        "admission_token_sha256",
        "approval_sha256",
        "contract_sha256",
        "run_id",
        "owner_pid",
        "owner_process_start",
        "evidence_root",
        "run_directory",
        "created_at",
    ];
    const CLAIM_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::Text,
        FieldKind::Integer,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
    ];

    const METADATA_FIELDS: &[&str] = &[
        "schema",
        "domain",
        "coordinates_sha256",
        "slot_indices_sha256",
        "native_indices_sha256",
        "selection_scores_sha256",
        "identity_keys_sha256",
        "signal_metadata_sha256",
        "admission_token_sha256",
        "binary_sha256",
        "source_closure_sha256",
        "feature_manifest_sha256",
        "search_input_sha256",
        "source_seed",
        "config_sha256",
        "encoder_manifest_sha256",
    ];
    const ACTUAL_COUNTER_FIELDS: &[&str] = &[
        "coarse_candidates_scored",
        "coarse_ligand_atom_ops",
        "coarse_receptor_overlap_checks",
        "detailed_candidates_scored",
        "detailed_atom_pair_checks",
        "pair_cap",
        "placement_pair_checks",
        "placement_attempts",
        "placement_transforms",
        "placement_successes",
        "placement_failures",
        "selector_pair_checks_reserved",
        "selector_pair_checks_total",
    ];
    const LEDGER_FIELDS: &[&str] = &[
        "schema",
        "domain",
        "coordinates_sha256",
        "metadata_sha256",
        "admission_token_sha256",
        "binary_sha256",
        "source_closure_sha256",
        "feature_manifest_sha256",
        "search_input_sha256",
        "source_seed",
        "config_sha256",
        "encoder_manifest_sha256",
        "actual_counters",
        "terminal_status",
        "failure_reason",
        "created_at",
    ];
    const RECEIPT_FIELDS: &[&str] = &[
        "receipt_schema_version",
        "receipt_kind",
        "terminal_status",
        "failure_reason",
        "admission_token_sha256",
        "binary_sha256",
        "source_closure_sha256",
        "feature_manifest_sha256",
        "search_input_sha256",
        "source_seed",
        "config_sha256",
        "encoder_manifest_sha256",
        "coordinates_sha256",
        "metadata_sha256",
        "ledger_sha256",
        "actual_counters",
        "created_at",
        "success",
        "partial_snapshot_sha256",
        "all_guards_passed",
        "native_indices_complete",
        "scores_complete",
    ];
    const RECEIPT_FAILURE_FIELDS: &[&str] = &[
        "receipt_schema_version",
        "receipt_kind",
        "terminal_status",
        "failure_reason",
        "admission_token_sha256",
        "binary_sha256",
        "source_closure_sha256",
        "feature_manifest_sha256",
        "search_input_sha256",
        "source_seed",
        "config_sha256",
        "encoder_manifest_sha256",
        "coordinates_sha256",
        "metadata_sha256",
        "ledger_sha256",
        "actual_counters",
        "created_at",
        "failed_at_stage",
        "error_code",
        "error_message",
        "partial_snapshot_sha256",
    ];
    const ENVELOPE_FIELDS: &[&str] = &["schema", "domain", "receipt_sha256"];

    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    enum FieldKind {
        Text,
        NullableText,
        HexDigest,
        NullableHexDigest,
        Integer,
        /// Integer that is null when the value was never admitted (the failure
        /// lane's `pair_cap` before `SelectionCap::new` succeeds).
        NullableInteger,
        Bool,
        Null,
        /// Success counter object: every counter, including `pair_cap`, is integer.
        Object,
        /// Failure counter object: `pair_cap` is null until a cap is admitted.
        ObjectFailure,
    }

    struct FieldSet {
        names: &'static [&'static str],
        kinds: &'static [FieldKind],
    }

    impl FieldSet {
        fn kind_of(&self, key: &str) -> Option<FieldKind> {
            self.names
                .iter()
                .position(|name| *name == key)
                .map(|index| self.kinds[index])
        }
    }

    const METADATA_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
    ];
    const ACTUAL_COUNTER_KINDS: &[FieldKind] = &[
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
    ];
    /// Failure lane counters: `pair_cap` is null until a positive cap is
    /// admitted, and a zero cap is never written. All observed counters remain
    /// integers because they are actual loop counts.
    const ACTUAL_COUNTER_FAILURE_KINDS: &[FieldKind] = &[
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::NullableInteger,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
        FieldKind::Integer,
    ];
    const LEDGER_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::Object,
        FieldKind::Text,
        FieldKind::Null,
        FieldKind::Text,
    ];
    const LEDGER_FAILURE_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::HexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::HexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::HexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::ObjectFailure,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
    ];
    const RECEIPT_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Null,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::HexDigest,
        FieldKind::Object,
        FieldKind::Text,
        FieldKind::Bool,
        FieldKind::Null,
        FieldKind::Bool,
        FieldKind::Bool,
        FieldKind::Bool,
    ];
    // P0-1: a failure receipt is only produced after the failure ledger was
    // written and verified, so `ledger_sha256` is structurally non-null here.
    // The builder enforces the same invariant before any bytes are written.
    const RECEIPT_FAILURE_KINDS: &[FieldKind] = &[
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::HexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::HexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::HexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::NullableHexDigest,
        FieldKind::HexDigest,
        FieldKind::ObjectFailure,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::Text,
        FieldKind::NullableHexDigest,
    ];
    const ENVELOPE_KINDS: &[FieldKind] = &[FieldKind::Text, FieldKind::Text, FieldKind::HexDigest];

    const METADATA_SET: FieldSet = FieldSet {
        names: METADATA_FIELDS,
        kinds: METADATA_KINDS,
    };
    const ACTUAL_COUNTER_SET: FieldSet = FieldSet {
        names: ACTUAL_COUNTER_FIELDS,
        kinds: ACTUAL_COUNTER_KINDS,
    };
    const ACTUAL_COUNTER_FAILURE_SET: FieldSet = FieldSet {
        names: ACTUAL_COUNTER_FIELDS,
        kinds: ACTUAL_COUNTER_FAILURE_KINDS,
    };
    const LEDGER_SET: FieldSet = FieldSet {
        names: LEDGER_FIELDS,
        kinds: LEDGER_KINDS,
    };
    const LEDGER_FAILURE_SET: FieldSet = FieldSet {
        names: LEDGER_FIELDS,
        kinds: LEDGER_FAILURE_KINDS,
    };
    const RECEIPT_SET: FieldSet = FieldSet {
        names: RECEIPT_FIELDS,
        kinds: RECEIPT_KINDS,
    };
    const RECEIPT_FAILURE_SET: FieldSet = FieldSet {
        names: RECEIPT_FAILURE_FIELDS,
        kinds: RECEIPT_FAILURE_KINDS,
    };
    const ENVELOPE_SET: FieldSet = FieldSet {
        names: ENVELOPE_FIELDS,
        kinds: ENVELOPE_KINDS,
    };
    const TERMINAL_COMMIT_SET: FieldSet = FieldSet {
        names: TERMINAL_COMMIT_FIELDS,
        kinds: TERMINAL_COMMIT_KINDS,
    };
    const TERMINAL_COMMIT_V2_SET: FieldSet = FieldSet {
        names: TERMINAL_COMMIT_V2_FIELDS,
        kinds: TERMINAL_COMMIT_V2_KINDS,
    };
    const EVENT_PAYLOAD_SET: FieldSet = FieldSet {
        names: EVENT_PAYLOAD_FIELDS,
        kinds: EVENT_PAYLOAD_KINDS,
    };
    const CLAIM_SET: FieldSet = FieldSet {
        names: CLAIM_FIELDS,
        kinds: CLAIM_KINDS,
    };

    /// Hash of a caller supplied selection feature manifest.
    #[must_use]
    pub fn selection_manifest_sha256(manifest: &str) -> [u8; 32] {
        selection_digest(MANIFEST_DOMAIN, manifest.as_bytes())
    }

    /// Stable snake_case name of a selection error code, used in evidence documents.
    #[must_use]
    pub fn selection_error_code_name(code: SearchErrorCode) -> &'static str {
        match code {
            SearchErrorCode::EmptyLigand => "empty_ligand",
            SearchErrorCode::EmptySurface => "empty_surface",
            SearchErrorCode::MissingLigandAnchor => "missing_ligand_anchor",
            SearchErrorCode::TooManyItems => "too_many_items",
            SearchErrorCode::InvalidConfiguration => "invalid_configuration",
            SearchErrorCode::NonFiniteInput => "non_finite_input",
            SearchErrorCode::InvalidRadius => "invalid_radius",
            SearchErrorCode::InvalidAtomParameter => "invalid_atom_parameter",
            SearchErrorCode::InvalidDirection => "invalid_direction",
            SearchErrorCode::AtomIndexOutOfRange => "atom_index_out_of_range",
            SearchErrorCode::DuplicateIdentifier => "duplicate_identifier",
            SearchErrorCode::NoCompatibleAnchors => "no_compatible_anchors",
            SearchErrorCode::AllocationOverflow => "allocation_overflow",
            SearchErrorCode::CompositeWorkLimit => "composite_work_limit",
            SearchErrorCode::Evaluator => "evaluator",
            SearchErrorCode::NonFiniteEvaluation => "non_finite_evaluation",
            SearchErrorCode::InternalInvariant => "internal_invariant",
            _ => "unclassified",
        }
    }

    /// Terminal status of an A2/FC02 selection run.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum SelectionTerminalStatus {
        Success,
        Failure,
        ContractViolation,
        Aborted,
    }

    impl SelectionTerminalStatus {
        /// Canonical upper snake_case spelling used in every evidence document.
        #[must_use]
        pub const fn as_str(self) -> &'static str {
            match self {
                Self::Success => "SUCCESS",
                Self::Failure => "FAILURE",
                Self::ContractViolation => "CONTRACT_VIOLATION",
                Self::Aborted => "ABORTED",
            }
        }

        const fn tag(self) -> u32 {
            match self {
                Self::Success => 1,
                Self::Failure => 2,
                Self::ContractViolation => 3,
                Self::Aborted => 4,
            }
        }
    }

    /// Kind of terminal receipt document.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum SelectionReceiptKind {
        Success,
        Failure,
        ContractViolation,
        Aborted,
    }

    impl SelectionReceiptKind {
        /// Canonical receipt kind spelling from the freeze addendum.
        #[must_use]
        pub const fn as_str(self) -> &'static str {
            match self {
                Self::Success => "SUCCESS_RECEIPT",
                Self::Failure => "FAILURE_RECEIPT",
                Self::ContractViolation => "CONTRACT_VIOLATION_RECEIPT",
                Self::Aborted => "ABORTED_RECEIPT",
            }
        }

        const fn for_terminal(status: SelectionTerminalStatus) -> Self {
            match status {
                SelectionTerminalStatus::Success => Self::Success,
                SelectionTerminalStatus::Failure => Self::Failure,
                SelectionTerminalStatus::ContractViolation => Self::ContractViolation,
                SelectionTerminalStatus::Aborted => Self::Aborted,
            }
        }
    }

    /// Stage at which the selection run stopped.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum SelectionStage {
        AdmissionToken,
        EvidenceInitialisation,
        PairCapAdmission,
        ConfigurationValidation,
        InputValidation,
        Preflight,
        Placement,
        CoarseSelection,
        DetailedSelection,
        CounterValidation,
        CapValidation,
        SnapshotAssembly,
        ReceiptSeal,
        EvidencePersist,
    }

    impl SelectionStage {
        /// Canonical snake_case stage spelling used in evidence documents.
        #[must_use]
        pub const fn as_str(self) -> &'static str {
            match self {
                Self::AdmissionToken => "admission_token",
                Self::EvidenceInitialisation => "evidence_initialisation",
                Self::PairCapAdmission => "pair_cap_admission",
                Self::ConfigurationValidation => "configuration_validation",
                Self::InputValidation => "input_validation",
                Self::Preflight => "preflight",
                Self::Placement => "placement",
                Self::CoarseSelection => "coarse_selection",
                Self::DetailedSelection => "detailed_selection",
                Self::CounterValidation => "counter_validation",
                Self::CapValidation => "cap_validation",
                Self::SnapshotAssembly => "snapshot_assembly",
                Self::ReceiptSeal => "receipt_seal",
                Self::EvidencePersist => "evidence_persist",
            }
        }

        const fn tag(self) -> u32 {
            match self {
                Self::AdmissionToken => 1,
                Self::EvidenceInitialisation => 2,
                Self::PairCapAdmission => 3,
                Self::ConfigurationValidation => 4,
                Self::InputValidation => 5,
                Self::Preflight => 6,
                Self::Placement => 7,
                Self::CoarseSelection => 8,
                Self::DetailedSelection => 9,
                Self::CounterValidation => 10,
                Self::CapValidation => 11,
                Self::SnapshotAssembly => 12,
                Self::ReceiptSeal => 13,
                Self::EvidencePersist => 14,
            }
        }

        /// Whether the run holds a selection-stage state worth preserving.
        #[must_use]
        pub const fn retains_partial_snapshot(self) -> bool {
            matches!(
                self,
                Self::Placement
                    | Self::CoarseSelection
                    | Self::DetailedSelection
                    | Self::CounterValidation
                    | Self::CapValidation
                    | Self::SnapshotAssembly
                    | Self::ReceiptSeal
                    | Self::EvidencePersist
            )
        }
    }

    /// Provenance values a caller must supply for a terminal evidence document.
    ///
    /// Merge resolution: all four digests are required and must be non-zero.
    /// FC01 required the binary, feature-manifest and encoder-manifest digests
    /// but hard-coded the G0 source closure; FC02 required the source closure
    /// and feature manifest but allowed the binary and encoder digests to be
    /// null. The merged branch requires every digest the frozen receipt and
    /// ledger expose, so a SUCCESS receipt can never claim a nullable provenance
    /// field. The A2 bridge reads the closure/manifest from the build-time
    /// environment and accepts the binary/encoder digests from the caller; the
    /// FC03 binding must replace caller-supplied placeholders with the digests
    /// of the exact artifact actually executed. A run is refused before any
    /// evidence exists when a digest is absent or all-zero.
    #[derive(Clone, Debug, PartialEq, Eq)]
    pub struct SelectionProvenance {
        pub binary_sha256: [u8; 32],
        pub source_closure_sha256: [u8; 32],
        pub feature_manifest_sha256: [u8; 32],
        pub encoder_manifest_sha256: [u8; 32],
    }

    impl SelectionProvenance {
        /// Build a complete, non-zero provenance record.
        pub fn new(
            binary_sha256: [u8; 32],
            source_closure_sha256: [u8; 32],
            feature_manifest_sha256: [u8; 32],
            encoder_manifest_sha256: [u8; 32],
        ) -> Result<Self, SearchError> {
            let provenance = Self {
                binary_sha256,
                source_closure_sha256,
                feature_manifest_sha256,
                encoder_manifest_sha256,
            };
            provenance.validate()?;
            Ok(provenance)
        }

        fn validate(&self) -> Result<(), SearchError> {
            for (label, digest) in [
                ("binary", self.binary_sha256),
                ("source closure", self.source_closure_sha256),
                ("feature manifest", self.feature_manifest_sha256),
                ("encoder manifest", self.encoder_manifest_sha256),
            ] {
                if digest == [0u8; 32] {
                    return invalid_config(&format!(
                        "selection provenance {label} digest is all zero; bind the artifact actually executed"
                    ));
                }
            }
            Ok(())
        }
    }

    /// Canonical evidence root. Every FC02 file is created below this directory.
    ///
    /// `open` rejects symlinked or non-directory roots, canonicalises the path,
    /// and creates the directory when it does not exist. The canonical directory
    /// is then held open for the lifetime of the value and every child is
    /// created relative to that descriptor, so replacing the root path with a
    /// symlink after validation cannot redirect a write. Per-run directories are
    /// published with one atomic rename and are never overwritten.
    #[derive(Clone, Debug)]
    pub struct SelectionEvidenceRoot {
        canonical: PathBuf,
        handle: Arc<File>,
    }

    impl SelectionEvidenceRoot {
        /// Open (or create) the evidence root.
        pub fn open(path: impl AsRef<Path>) -> Result<Self, SearchError> {
            let requested = path.as_ref();
            if requested.as_os_str().is_empty() {
                return Err(SearchError::new(
                    SearchErrorCode::InvalidConfiguration,
                    "selection evidence root path is empty",
                ));
            }
            match std::fs::symlink_metadata(requested) {
                Ok(metadata) => {
                    if metadata.file_type().is_symlink() {
                        return Err(SearchError::new(
                            SearchErrorCode::InvalidConfiguration,
                            format!(
                                "selection evidence root {} is a symbolic link; symlinked evidence roots are rejected",
                                requested.display()
                            ),
                        ));
                    }
                    if !metadata.is_dir() {
                        return Err(SearchError::new(
                            SearchErrorCode::InvalidConfiguration,
                            format!(
                                "selection evidence root {} exists and is not a directory",
                                requested.display()
                            ),
                        ));
                    }
                }
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                    std::fs::create_dir_all(requested)
                        .map_err(|error| evidence_root_error("create", requested, error))?;
                }
                Err(error) => return Err(evidence_root_error("inspect", requested, error)),
            }
            let canonical = std::fs::canonicalize(requested)
                .map_err(|error| evidence_root_error("canonicalize", requested, error))?;
            let metadata = std::fs::metadata(&canonical)
                .map_err(|error| evidence_root_error("inspect", &canonical, error))?;
            if !metadata.is_dir() {
                return Err(SearchError::new(
                    SearchErrorCode::InvalidConfiguration,
                    format!(
                        "selection evidence root {} is not a directory after canonicalization",
                        canonical.display()
                    ),
                ));
            }
            let handle = open_directory_handle(&canonical, &canonical, Some(&canonical))?;
            if let Some(parent) = canonical.parent() {
                sync_directory(parent)?;
            }
            Ok(Self {
                canonical,
                handle: Arc::new(handle),
            })
        }

        /// Canonical absolute path of the evidence root.
        #[must_use]
        pub fn path(&self) -> &Path {
            &self.canonical
        }

        /// Path of the append-only external failure event log.
        #[must_use]
        pub fn external_log_path(&self) -> PathBuf {
            self.canonical.join(EXTERNAL_LOG_FILE)
        }

        fn run_directory(&self, admission_token_sha256: [u8; 32]) -> PathBuf {
            self.canonical
                .join("runs")
                .join(hex_digest(admission_token_sha256))
        }

        /// Append one line to the external failure event log through the pinned
        /// root descriptor, so the append never follows a symlinked log or
        /// resolves the root path again.
        fn append_external(&self, bytes: &[u8]) -> Result<(), SearchError> {
            let root = self.pinned_root()?;
            root.append_file(EXTERNAL_LOG_FILE, &self.canonical, bytes)?;
            Ok(())
        }

        fn pinned_root(&self) -> Result<PinnedDirectory, SearchError> {
            PinnedDirectory::from_shared(&self.canonical, &self.handle)
        }

        /// Open (creating when absent) the `runs` directory below the pinned root.
        fn runs_directory(&self) -> Result<PinnedDirectory, SearchError> {
            let root = self.pinned_root()?;
            root.child_directory_or_create("runs", &self.canonical)
        }

        /// Open (creating when absent) the `runs/.staging` directory.
        fn staging_parent_directory(&self) -> Result<PinnedDirectory, SearchError> {
            let runs = self.runs_directory()?;
            runs.child_directory_or_create(STAGING_DIRECTORY_NAME, &self.canonical)
        }

        /// Mark every run directory that never reached its terminal commit as
        /// `INCOMPLETE`, and return the directories that were marked.
        ///
        /// Intended to run once at process startup, before this process starts
        /// any writer. Directories modified within [`RECOVERY_GRACE_SECONDS`] are
        /// skipped so a run still in flight in another thread is never marked
        /// incomplete; run directories are otherwise never deleted or rewritten.
        ///
        /// # Errors
        ///
        /// Returns an [`SearchError`] when the runs directory or the staging
        /// directory cannot be inspected, or when a directory that must be
        /// marked cannot be opened without following a symlink.
        pub fn recover_incomplete_runs(&self) -> Result<Vec<PathBuf>, SearchError> {
            let mut marked: Vec<PathBuf> = Vec::new();
            let runs = self.runs_directory()?;
            let locks = self.locks_directory()?;
            collect_incomplete_runs(&runs, &self.canonical, &locks, &mut marked)?;
            let staging = runs.path().join(STAGING_DIRECTORY_NAME);
            match std::fs::symlink_metadata(&staging) {
                Ok(metadata) => {
                    if metadata.file_type().is_symlink() {
                        return Err(contract_violation_error(format!(
                            "selection evidence staging directory {} is a symbolic link",
                            staging.display()
                        )));
                    }
                    if metadata.is_dir() {
                        let pinned = runs.open_child(STAGING_DIRECTORY_NAME, &self.canonical)?;
                        collect_incomplete_runs(&pinned, &self.canonical, &locks, &mut marked)?;
                    }
                }
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
                Err(error) => {
                    return Err(evidence_io_error("inspect staging directory", &staging, error));
                }
            }
            Ok(marked)
        }
    }

    /// One-shot admission token. `consume` succeeds exactly once per value.
    #[derive(Debug)]
    pub struct SelectionAdmission {
        state: AtomicU8,
        approval_sha256: Option<[u8; 32]>,
    }

    impl SelectionAdmission {
        /// Create an unconsumed admission token without approval binding.
        ///
        /// Retained for source compatibility. `initialise_run` refuses to write
        /// a new claim with an approval-less admission; use
        /// [`SelectionAdmission::new_with_approval`] for a new run.
        #[must_use]
        pub const fn new() -> Self {
            Self {
                state: AtomicU8::new(0),
                approval_sha256: None,
            }
        }

        /// Create an unconsumed admission token bound to the verified owner
        /// approval record digest.
        #[must_use]
        pub const fn new_with_approval(approval_sha256: [u8; 32]) -> Self {
            Self {
                state: AtomicU8::new(0),
                approval_sha256: Some(approval_sha256),
            }
        }

        /// Verified owner approval record digest, if one was supplied.
        #[must_use]
        pub const fn approval_sha256(&self) -> Option<[u8; 32]> {
            self.approval_sha256
        }

        /// Consume the token, returning an error when it was already consumed.
        pub fn consume(&self) -> Result<(), SearchError> {
            self.state
                .compare_exchange(0, 1, Ordering::AcqRel, Ordering::Acquire)
                .map(|_| ())
                .map_err(|_| {
                    SearchError::new(
                        SearchErrorCode::InvalidConfiguration,
                        "selection admission token was already consumed; the A2 token is one-shot",
                    )
                })
        }

        /// Whether the token was consumed, successfully or not.
        #[must_use]
        pub fn is_consumed(&self) -> bool {
            self.state.load(Ordering::Acquire) != 0
        }
    }

    impl Default for SelectionAdmission {
        fn default() -> Self {
            Self::new()
        }
    }

    /// One selected slot row.
    #[derive(Clone, Debug, PartialEq)]
    pub struct SelectionRow {
        pub slot_index: usize,
        pub identity_key: CandidateKey,
        pub placement_mode: PlacementMode,
        pub coordinates_angstrom: Vec<Vec3>,
        pub anchor_fit_rmsd_angstrom: f64,
        pub coarse_score: f64,
        pub detailed_score: f64,
        pub minimum_receptor_gap_angstrom: Option<f64>,
    }

    /// Canonical metadata document bytes and their domain-framed digest.
    #[derive(Clone, Debug, PartialEq, Eq)]
    pub struct SelectionMetadata {
        pub json: String,
        pub sha256: [u8; 32],
    }

    /// Canonical run ledger document bytes and their domain-framed digest.
    #[derive(Clone, Debug, PartialEq, Eq)]
    pub struct SelectionLedger {
        pub json: String,
        pub sha256: [u8; 32],
    }

    /// Canonical terminal receipt bytes and their domain-framed digest.
    #[derive(Clone, Debug, PartialEq, Eq)]
    pub struct SelectionReceipt {
        pub json: String,
        pub sha256: [u8; 32],
        pub receipt_schema_version: &'static str,
        pub receipt_kind: &'static str,
        pub terminal_status: String,
        pub admission_token_sha256: [u8; 32],
        pub binary_sha256: [u8; 32],
        pub source_closure_sha256: &'static str,
        pub feature_manifest_sha256: [u8; 32],
        pub search_input_sha256: Option<[u8; 32]>,
        pub source_seed_hex: String,
        pub config_sha256: Option<[u8; 32]>,
        pub encoder_manifest_sha256: Option<[u8; 32]>,
        pub coordinates_sha256: Option<[u8; 32]>,
        pub metadata_sha256: Option<[u8; 32]>,
        pub ledger_sha256: Option<[u8; 32]>,
        pub pair_cap: u64,
        pub created_at: String,
    }

    impl SelectionReceipt {
        /// Recompute and compare the receipt digest from the document bytes.
        #[must_use]
        pub fn has_valid_sha256(&self) -> bool {
            selection_digest(RECEIPT_DOMAIN, self.json.as_bytes()) == self.sha256
        }
    }

    /// Canonical envelope bytes and their domain-framed digest.
    #[derive(Clone, Debug, PartialEq, Eq)]
    pub struct SelectionEnvelope {
        pub json: String,
        pub sha256: [u8; 32],
    }

    /// Success evidence paths and digests attached to a successful snapshot.
    #[derive(Clone, Debug, PartialEq)]
    pub struct SelectionEvidence {
        pub schema_id: &'static str,
        pub run_directory: PathBuf,
        pub partial_snapshot_path: Option<PathBuf>,
        pub partial_snapshot_sha256: Option<[u8; 32]>,
        pub metadata_path: PathBuf,
        pub metadata_sha256: [u8; 32],
        pub ledger_path: PathBuf,
        pub ledger_payload_sha256: [u8; 32],
        pub ledger_document_sha256: [u8; 32],
        pub receipt_path: PathBuf,
        pub receipt_sha256: [u8; 32],
        pub envelope_path: PathBuf,
        pub envelope_sha256: [u8; 32],
        pub failure_ledger_path: PathBuf,
        pub external_log_path: PathBuf,
        pub external_terminal_entry: Option<String>,
        /// Whether the external projection event was durably appended.
        pub external_log_status: SelectionExternalLogStatus,
        pub created_at: String,
    }

    /// Result of a successful selection-only run.
    #[derive(Clone, Debug, PartialEq)]
    pub struct SelectionSnapshot {
        pub rows: Vec<SelectionRow>,
        pub coarse_indices: Vec<usize>,
        pub refinement_indices: Vec<usize>,
        pub coarse_scores: Vec<f64>,
        pub detailed_scores: Vec<f64>,
        pub counters: SelectionCounters,
        pub pair_cap: u64,
        pub metadata: SelectionMetadata,
        pub ledger: SelectionLedger,
        pub receipt: SelectionReceipt,
        pub envelope: SelectionEnvelope,
        pub config_sha256: [u8; 32],
        pub input_sha256: [u8; 32],
        pub selection_only: bool,
        /// Whether the external event log projection was durably appended.
        pub external_log_status: SelectionExternalLogStatus,
        pub evidence: SelectionEvidence,
    }

    /// FC02 terminal failure evidence.
    ///
    /// Construction never fabricates a success document: `terminal_status` is
    /// `SUCCESS` only inside a successful `SelectionSnapshot`. A failed run
    /// reports the stage, the consumed token, the counters observed at the
    /// failure point, the optional partial snapshot digest, and every evidence
    /// path that was actually written.
    #[derive(Clone, Debug)]
    pub enum SelectionFailureKind {
        ClaimApprovalConflict,
        RecoveryRequired,
        ApprovalRequired,
        Other,
    }

    #[derive(Clone, Debug)]
    pub struct SelectionFailure {
        pub terminal_status: SelectionTerminalStatus,
        pub failure_kind: SelectionFailureKind,
        pub receipt_kind: SelectionReceiptKind,
        pub error: SearchError,
        pub failed_at_stage: SelectionStage,
        pub counters: Option<SelectionCounters>,
        pub input_sha256: Option<[u8; 32]>,
        pub config_sha256: Option<[u8; 32]>,
        pub source_seed: [u8; 32],
        pub admission_token_sha256: [u8; 32],
        pub consumed_token: bool,
        pub run_directory: Option<PathBuf>,
        pub partial_snapshot_path: Option<PathBuf>,
        pub partial_snapshot_sha256: Option<[u8; 32]>,
        pub receipt_path: Option<PathBuf>,
        pub receipt_sha256: Option<[u8; 32]>,
        pub metadata_path: Option<PathBuf>,
        pub metadata_sha256: Option<[u8; 32]>,
        pub ledger_path: Option<PathBuf>,
        pub ledger_payload_sha256: Option<[u8; 32]>,
        pub ledger_document_sha256: Option<[u8; 32]>,
        pub envelope_path: Option<PathBuf>,
        pub envelope_sha256: Option<[u8; 32]>,
        pub failure_ledger_path: Option<PathBuf>,
        pub failure_ledger_entry: Option<String>,
        pub failure_ledger_sha256: Option<[u8; 32]>,
        pub external_log_path: Option<PathBuf>,
        pub external_terminal_entry: Option<String>,
        /// Whether the external projection event was durably appended.
        pub external_log_status: SelectionExternalLogStatus,
        /// Set when the failure came from admission-token ownership recovery.
        pub lock_outcome: Option<SelectionLockOutcome>,
        pub evidence_written: bool,
        pub evidence_error: Option<String>,
        pub started_at: String,
        pub finished_at: String,
    }

    impl SelectionFailure {
        /// Error code of the underlying failure.
        #[must_use]
        pub fn code(&self) -> SearchErrorCode {
            self.error.code()
        }

        /// Error detail of the underlying failure.
        #[must_use]
        pub fn detail(&self) -> &str {
            self.error.detail()
        }

        /// True only for a core-typed claim/approval conflict. The caller may
        /// use this to invalidate exactly the rejected cache entry.
        #[must_use]
        pub fn is_claim_approval_conflict(&self) -> bool {
            matches!(self.failure_kind, SelectionFailureKind::ClaimApprovalConflict)
        }

        /// Terminal status of the failed run.
        #[must_use]
        pub const fn terminal_status(&self) -> SelectionTerminalStatus {
            self.terminal_status
        }

        /// FC02 terminal reason string (`<code>: <detail>`).
        #[must_use]
        pub fn reason(&self) -> String {
            format!(
                "{}: {}",
                selection_error_code_name(self.error.code()),
                self.error.detail()
            )
        }

        /// Selection-only runs never execute the refinement stage.
        #[must_use]
        pub const fn selection_only(&self) -> bool {
            true
        }

        /// Selection-only runs never execute the refinement stage.
        #[must_use]
        pub const fn stop_before_refinement(&self) -> bool {
            true
        }
    }

    impl std::fmt::Display for SelectionFailure {
        fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            write!(formatter, "{}", self.reason())
        }
    }

    impl std::error::Error for SelectionFailure {}

    // ------------------------------------------------------------------
    // Canonical JSON
    // ------------------------------------------------------------------

    #[derive(Clone, Debug, PartialEq, Eq)]
    enum CanonicalJson {
        Null,
        Boolean(bool),
        Integer(u64),
        Text(String),
        Array(Vec<CanonicalJson>),
        Object(BTreeMap<String, CanonicalJson>),
    }

    fn json_object(entries: Vec<(&str, CanonicalJson)>) -> CanonicalJson {
        let mut map = BTreeMap::new();
        for (key, value) in entries {
            map.insert(key.to_owned(), value);
        }
        CanonicalJson::Object(map)
    }

    fn json_text(value: impl Into<String>) -> CanonicalJson {
        CanonicalJson::Text(value.into())
    }

    fn json_int(value: u64) -> CanonicalJson {
        CanonicalJson::Integer(value)
    }

    fn json_bool(value: bool) -> CanonicalJson {
        CanonicalJson::Boolean(value)
    }

    fn json_null() -> CanonicalJson {
        CanonicalJson::Null
    }

    fn json_hex(value: [u8; 32]) -> CanonicalJson {
        json_text(hex_digest(value))
    }

    fn json_optional_hex(value: Option<[u8; 32]>) -> CanonicalJson {
        value.map_or_else(json_null, json_hex)
    }

    fn json_array(values: Vec<CanonicalJson>) -> CanonicalJson {
        CanonicalJson::Array(values)
    }

    fn canonical_json_text(value: &CanonicalJson) -> Result<String, SearchError> {
        let mut output = String::new();
        write_canonical_json(value, &mut output, 0)?;
        Ok(output)
    }

    fn write_canonical_json(
        value: &CanonicalJson,
        output: &mut String,
        depth: usize,
    ) -> Result<(), SearchError> {
        if depth > MAX_CANONICAL_JSON_DEPTH {
            return Err(SearchError::new(
                SearchErrorCode::InternalInvariant,
                "canonical selection evidence JSON exceeded the maximum depth of 8",
            ));
        }
        match value {
            CanonicalJson::Null => output.push_str("null"),
            CanonicalJson::Boolean(flag) => {
                output.push_str(if *flag { "true" } else { "false" });
            }
            CanonicalJson::Integer(number) => output.push_str(&number.to_string()),
            CanonicalJson::Text(text) => write_json_string(text, output)?,
            CanonicalJson::Array(values) => {
                output.push('[');
                for (index, item) in values.iter().enumerate() {
                    if index > 0 {
                        output.push(',');
                    }
                    write_canonical_json(item, output, depth + 1)?;
                }
                output.push(']');
            }
            CanonicalJson::Object(entries) => {
                output.push('{');
                for (index, (key, item)) in entries.iter().enumerate() {
                    if index > 0 {
                        output.push(',');
                    }
                    write_json_string(key, output)?;
                    output.push(':');
                    write_canonical_json(item, output, depth + 1)?;
                }
                output.push('}');
            }
        }
        Ok(())
    }

    fn write_json_string(value: &str, output: &mut String) -> Result<(), SearchError> {
        output.push('"');
        for character in value.chars() {
            match character {
                '"' => output.push_str("\\\""),
                '\\' => output.push_str("\\\\"),
                '\n' => output.push_str("\\n"),
                '\r' => output.push_str("\\r"),
                '\t' => output.push_str("\\t"),
                '\u{0008}' => output.push_str("\\b"),
                '\u{000c}' => output.push_str("\\f"),
                control if (control as u32) < 0x20 => {
                    output.push_str(&format!("\\u{:04x}", control as u32));
                }
                printable => output.push(printable),
            }
        }
        output.push('"');
        Ok(())
    }

    // ------------------------------------------------------------------
    // Time, digests, filesystem safety
    // ------------------------------------------------------------------

    fn utc_now_rfc3339() -> String {
        let elapsed = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default();
        let seconds = elapsed.as_secs();
        let nanoseconds = elapsed.subsec_nanos();
        let (year, month, day) = civil_from_days((seconds / 86_400) as i64);
        let hour = (seconds % 86_400) / 3_600;
        let minute = (seconds % 3_600) / 60;
        let second = seconds % 60;
        format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}.{nanoseconds:09}Z")
    }

    fn civil_from_days(days_since_epoch: i64) -> (i64, u32, u32) {
        let shifted = days_since_epoch + 719_468;
        let era = if shifted >= 0 {
            shifted
        } else {
            shifted - 146_096
        } / 146_097;
        let day_of_era = shifted - era * 146_097;
        let year_of_era =
            (day_of_era - day_of_era / 1_460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
        let year = year_of_era + era * 400;
        let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
        let month_prime = (5 * day_of_year + 2) / 153;
        let day = day_of_year - (153 * month_prime + 2) / 5 + 1;
        let month = if month_prime < 10 {
            month_prime + 3
        } else {
            month_prime - 9
        };
        let year = if month <= 2 { year + 1 } else { year };
        (year, month as u32, day as u32)
    }

    fn hex_digest(value: [u8; 32]) -> String {
        const HEX: &[u8; 16] = b"0123456789abcdef";
        let mut output = String::with_capacity(64);
        for byte in value {
            output.push(char::from(HEX[usize::from(byte >> 4)]));
            output.push(char::from(HEX[usize::from(byte & 0x0f)]));
        }
        output
    }

    fn sha256_bytes(bytes: &[u8]) -> [u8; 32] {
        let mut hasher = crate::sha256::Sha256::new();
        hasher.update(bytes);
        hasher.finalize()
    }

    #[allow(dead_code)]
    fn read_file_digest(path: &Path) -> Result<[u8; 32], SearchError> {
        let bytes = std::fs::read(path).map_err(|error| evidence_io_error("read", path, error))?;
        Ok(sha256_bytes(&bytes))
    }

    fn sync_directory(path: &Path) -> Result<(), SearchError> {
        #[cfg(unix)]
        {
            let handle = open_directory_handle(path, path, None)?;
            handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync directory", path, error))?;
        }
        #[cfg(not(unix))]
        {
            let _ = path;
        }
        Ok(())
    }

    fn sync_parent_directory(path: &Path) -> Result<(), SearchError> {
        match path.parent() {
            Some(parent) => sync_directory(parent),
            None => Ok(()),
        }
    }

    /// Open `target` as a directory without following a symlink in the final
    /// component, then verify the descriptor instead of the caller's string.
    ///
    /// `expected` is the path the caller believes it opened; `root` is the
    /// canonical evidence root when one applies. Both are checked against the
    /// descriptor after the fact (see [`verify_descriptor_path`]).
    fn open_directory_handle(
        target: &Path,
        expected: &Path,
        root: Option<&Path>,
    ) -> Result<File, SearchError> {
        let mut options = OpenOptions::new();
        options.read(true);
        #[cfg(unix)]
        {
            options.custom_flags(SELECTION_O_NOFOLLOW | SELECTION_O_DIRECTORY);
        }
        let handle = options
            .open(target)
            .map_err(|error| evidence_io_error("open directory", expected, error))?;
        let metadata = handle
            .metadata()
            .map_err(|error| evidence_io_error("inspect opened directory", expected, error))?;
        if !metadata.is_dir() {
            return Err(contract_violation_error(format!(
                "selection evidence path {} was not opened as a directory",
                expected.display()
            )));
        }
        verify_descriptor_path(&handle, expected, root)?;
        Ok(handle)
    }

    /// Verify that an opened descriptor resolves to `expected`, and to a path
    /// inside `root` when one is supplied.
    ///
    /// On Linux the descriptor's real path is read from `/proc/self/fd`. That
    /// path is produced by the kernel from the inode the call actually opened,
    /// so it reports where the descriptor points rather than where the caller
    /// intended to look. A missing procfs is a hard failure: the merged evidence
    /// lane requires the containment check and never silently degrades.
    #[cfg(any(target_os = "linux", target_os = "android"))]
    fn verify_descriptor_path(
        handle: &File,
        expected: &Path,
        root: Option<&Path>,
    ) -> Result<(), SearchError> {
        let link = format!("/proc/self/fd/{}", handle.as_raw_fd());
        let resolved = std::fs::read_link(&link)
            .map_err(|error| evidence_io_error("resolve opened descriptor", expected, error))?;
        if resolved != expected {
            return Err(contract_violation_error(format!(
                "selection evidence open for {} resolved to {}; the path changed between verification and use",
                expected.display(),
                resolved.display()
            )));
        }
        if let Some(root) = root {
            if !resolved.starts_with(root) {
                return Err(contract_violation_error(format!(
                    "selection evidence path {} escaped the evidence root {}",
                    resolved.display(),
                    root.display()
                )));
            }
        }
        Ok(())
    }

    /// Non-Linux `unix` systems have no descriptor-path interface in `std`.
    ///
    /// The `O_NOFOLLOW` guard and the regular-file check still apply, but the
    /// resolved-path equality check cannot be performed; the residual race is
    /// recorded in `DURABILITY-P0-STATIC-REVIEW.md`.
    #[cfg(all(unix, not(any(target_os = "linux", target_os = "android"))))]
    fn verify_descriptor_path(
        _handle: &File,
        _expected: &Path,
        _root: Option<&Path>,
    ) -> Result<(), SearchError> {
        Ok(())
    }

    #[cfg(not(unix))]
    fn verify_descriptor_path(
        _handle: &File,
        _expected: &Path,
        _root: Option<&Path>,
    ) -> Result<(), SearchError> {
        Ok(())
    }

    /// A directory pinned by an open descriptor for the lifetime of one run.
    ///
    /// Child entries are created relative to the descriptor
    /// (`/proc/self/fd/<fd>/<name>` on Linux), so replacing the directory path
    /// with a symlink cannot redirect a create into a different parent. The
    /// final component is opened with `O_NOFOLLOW` and `create_new`; the opened
    /// descriptor is verified to be a regular file and its resolved path must
    /// equal the expected path below the canonical evidence root.
    /// Device and inode of a staged evidence file, captured at creation time.
    ///
    /// Publication is only accepted when the published entry is still this
    /// very inode; a replacement between the write and the rename can never be
    /// mistaken for this run's evidence.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    struct FileIdentity {
        device: u64,
        inode: u64,
    }

    #[derive(Debug)]
    struct PinnedDirectory {
        path: PathBuf,
        handle: File,
    }

    /// Typed outcome of a no-replace file creation. `Conflict` is a real
    /// `create_new` EEXIST; `Failed` is any other failure and may have left the
    /// path behind after the open.
    enum NewFileError {
        Conflict(SearchError),
        Failed(SearchError),
    }

    impl NewFileError {
        fn into_search_error(self) -> SearchError {
            match self {
                Self::Conflict(error) | Self::Failed(error) => error,
            }
        }
    }

    impl PinnedDirectory {
        fn open(path: &Path, root: &Path) -> Result<Self, SearchError> {
            let handle = open_directory_handle(path, path, Some(root))?;
            Ok(Self {
                path: path.to_path_buf(),
                handle,
            })
        }

        fn from_shared(path: &Path, handle: &Arc<File>) -> Result<Self, SearchError> {
            let handle = handle.try_clone().map_err(|error| {
                evidence_io_error("duplicate directory descriptor", path, error)
            })?;
            Ok(Self {
                path: path.to_path_buf(),
                handle,
            })
        }

        fn path(&self) -> &Path {
            &self.path
        }

        #[cfg(any(target_os = "linux", target_os = "android"))]
        fn child_path(&self, name: &str) -> PathBuf {
            PathBuf::from(format!("/proc/self/fd/{}", self.handle.as_raw_fd())).join(name)
        }

        #[cfg(not(any(target_os = "linux", target_os = "android")))]
        fn child_path(&self, name: &str) -> PathBuf {
            self.path.join(name)
        }

        fn sync(&self) -> Result<(), SearchError> {
            #[cfg(unix)]
            {
                self.handle
                    .sync_all()
                    .map_err(|error| evidence_io_error("fsync directory", &self.path, error))?;
            }
            Ok(())
        }

        /// Create a new file with `O_CREAT|O_EXCL` (and `O_NOFOLLOW`), fsync it
        /// and the directory, then verify the opened descriptor.
        /// Open a new file relative to the pinned directory descriptor with
        /// `O_CREAT | O_EXCL | O_NOFOLLOW`, preserving `create_new` semantics.
        fn create_file(
            &self,
            name: &str,
            root: &Path,
            bytes: &[u8],
        ) -> Result<PathBuf, NewFileError> {
            checked_child_name(name).map_err(NewFileError::Failed)?;
            let expected = self.path.join(name);
            let mut handle = self.create_new_file(name, expected.as_path())?;
            handle
                .write_all(bytes)
                .map_err(|error| evidence_io_error("write", &expected, error))
                .map_err(NewFileError::Failed)?;
            handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync", &expected, error))
                .map_err(NewFileError::Failed)?;
            let metadata = handle
                .metadata()
                .map_err(|error| evidence_io_error("inspect opened file", &expected, error))
                .map_err(NewFileError::Failed)?;
            if !metadata.is_file() {
                return Err(NewFileError::Failed(contract_violation_error(format!(
                    "selection evidence file {} was not created as a regular file",
                    expected.display()
                ))));
            }
            verify_descriptor_path(&handle, &expected, Some(root))
                .map_err(NewFileError::Failed)?;
            self.sync().map_err(NewFileError::Failed)?;
            Ok(expected)
        }

        /// Create a brand-new evidence file, prove it by reading the very bytes
        /// back through the same descriptor, and return the inode identity that
        /// publication must preserve.
        fn create_file_verified(
            &self,
            name: &str,
            root: &Path,
            bytes: &[u8],
        ) -> Result<(PathBuf, FileIdentity), SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            let descriptor = openat(
                &self.handle,
                name,
                OFlags::RDWR
                    | OFlags::CREATE
                    | OFlags::EXCL
                    | OFlags::NOFOLLOW
                    | OFlags::CLOEXEC,
                Mode::RUSR | Mode::WUSR | Mode::RGRP | Mode::ROTH,
            )
            .map_err(|error| evidence_errno_error("create", &expected, error))?;
            let stat = rustix::fs::fstat(&descriptor)
                .map_err(|error| evidence_errno_error("inspect", &expected, error))?;
            if FileType::from_raw_mode(stat.st_mode) != FileType::RegularFile {
                return Err(contract_violation_error(format!(
                    "selection evidence file {} was not created as a regular file",
                    expected.display()
                )));
            }
            let identity = FileIdentity {
                device: stat.st_dev,
                inode: stat.st_ino,
            };
            let mut handle = File::from(descriptor);
            handle
                .write_all(bytes)
                .map_err(|error| evidence_io_error("write", &expected, error))?;
            handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync", &expected, error))?;
            // R35-06: the freshly written bytes are read back through the same
            // descriptor, so a short or mutated write is caught before publish.
            #[cfg(unix)]
            {
                let mut observed = vec![0u8; bytes.len()];
                std::os::unix::fs::FileExt::read_exact_at(&handle, &mut observed, 0)
                    .map_err(|error| evidence_io_error("verify", &expected, error))?;
                if observed != bytes {
                    return Err(commit_state_unknown_error(format!(
                        "{SELECTION_COMMIT_STATE_UNKNOWN}: selection evidence file {} did not read back as the bytes that were written; the run is not committed",
                        expected.display()
                    )));
                }
            }
            verify_descriptor_path(&handle, &expected, Some(root))?;
            self.sync()?;
            Ok((expected, identity))
        }

        /// Prove a published entry is still the inode that was staged, opening
        /// it through the published descriptor with `O_NOFOLLOW`.
        fn verify_published_identity(
            &self,
            name: &str,
            root: &Path,
            identity: FileIdentity,
        ) -> Result<(), SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            let descriptor = openat(
                &self.handle,
                name,
                OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
                Mode::empty(),
            )
            .map_err(|error| evidence_errno_error("open published", &expected, error))?;
            let stat = rustix::fs::fstat(&descriptor)
                .map_err(|error| evidence_errno_error("inspect published", &expected, error))?;
            if FileType::from_raw_mode(stat.st_mode) != FileType::RegularFile
                || stat.st_dev != identity.device
                || stat.st_ino != identity.inode
            {
                return Err(commit_state_unknown_error(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: published evidence file {} is not the inode that was staged; the commit state is unknown",
                    expected.display()
                )));
            }
            let published = File::from(descriptor);
            verify_descriptor_path(&published, &expected, Some(root))?;
            Ok(())
        }

        /// Publish the staged directory and then prove every listed evidence
        /// file survived the rename as the same inode, syncing both parents.
        fn publish_verified(
            &mut self,
            staging_parent_handle: &File,
            runs_handle: &File,
            final_path: &Path,
            root: &Path,
            files: &[(&str, FileIdentity)],
        ) -> Result<(), SearchError> {
            sync_parent_directory(self.path.as_path())?;
            self.publish(staging_parent_handle, runs_handle, final_path, root)?;
            sync_parent_directory(final_path)?;
            for (name, identity) in files {
                self.verify_published_identity(name, root, *identity)?;
            }
            Ok(())
        }

        /// Descriptor-relative no-follow create of a brand-new file.
        #[cfg(any(target_os = "linux", target_os = "android"))]
        fn create_new_file(&self, name: &str, expected: &Path) -> Result<File, NewFileError> {
            let descriptor = openat(
                &self.handle,
                name,
                OFlags::WRONLY
                    | OFlags::CREATE
                    | OFlags::EXCL
                    | OFlags::NOFOLLOW
                    | OFlags::CLOEXEC,
                Mode::RUSR | Mode::WUSR | Mode::RGRP | Mode::ROTH,
            )
            .map_err(|errno| {
                let conflict = claim_create_errno_conflict(errno);
                let error = evidence_errno_error("create", expected, errno);
                if conflict {
                    NewFileError::Conflict(error)
                } else {
                    NewFileError::Failed(error)
                }
            })?;
            Ok(File::from(descriptor))
        }

        #[cfg(not(any(target_os = "linux", target_os = "android")))]
        fn create_new_file(&self, name: &str, expected: &Path) -> Result<File, NewFileError> {
            let mut options = OpenOptions::new();
            options.write(true).create_new(true);
            #[cfg(unix)]
            {
                options.custom_flags(SELECTION_O_NOFOLLOW);
            }
            options
                .open(self.child_path(name))
                .map_err(|error| {
                    let conflict = error.kind() == std::io::ErrorKind::AlreadyExists;
                    let error = evidence_io_error("create", expected, error);
                    if conflict {
                        NewFileError::Conflict(error)
                    } else {
                        NewFileError::Failed(error)
                    }
                })
        }

        /// Append to an existing file (creating it when absent) relative to the
        /// pinned directory descriptor with `O_NOFOLLOW`.
        fn append_file(
            &self,
            name: &str,
            root: &Path,
            bytes: &[u8],
        ) -> Result<PathBuf, SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            let mut handle = self.append_new_file(name, expected.as_path())?;
            handle
                .write_all(bytes)
                .map_err(|error| evidence_io_error("append", &expected, error))?;
            handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync append", &expected, error))?;
            let metadata = handle
                .metadata()
                .map_err(|error| evidence_io_error("inspect opened file", &expected, error))?;
            if !metadata.is_file() {
                return Err(contract_violation_error(format!(
                    "selection evidence append target {} is not a regular file",
                    expected.display()
                )));
            }
            verify_descriptor_path(&handle, &expected, Some(root))?;
            self.sync()?;
            Ok(expected)
        }

        #[cfg(any(target_os = "linux", target_os = "android"))]
        fn append_new_file(&self, name: &str, expected: &Path) -> Result<File, SearchError> {
            let descriptor = openat(
                &self.handle,
                name,
                OFlags::WRONLY
                    | OFlags::CREATE
                    | OFlags::APPEND
                    | OFlags::NOFOLLOW
                    | OFlags::CLOEXEC,
                Mode::RUSR | Mode::WUSR | Mode::RGRP | Mode::ROTH,
            )
            .map_err(|error| evidence_errno_error("open for append", expected, error))?;
            Ok(File::from(descriptor))
        }

        #[cfg(not(any(target_os = "linux", target_os = "android")))]
        fn append_new_file(&self, name: &str, expected: &Path) -> Result<File, SearchError> {
            let mut options = OpenOptions::new();
            options.create(true).append(true);
            #[cfg(unix)]
            {
                options.custom_flags(SELECTION_O_NOFOLLOW);
            }
            options
                .open(self.child_path(name))
                .map_err(|error| evidence_io_error("open for append", expected, error))
        }

        /// Read a regular file by descriptor (no-follow final component).
        fn read_file(&self, name: &str, root: &Path) -> Result<Vec<u8>, SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            let mut options = OpenOptions::new();
            options.read(true);
            #[cfg(unix)]
            {
                options.custom_flags(SELECTION_O_NOFOLLOW);
            }
            let mut handle = options
                .open(self.child_path(name))
                .map_err(|error| evidence_io_error("read", &expected, error))?;
            let metadata = handle
                .metadata()
                .map_err(|error| evidence_io_error("inspect opened file", &expected, error))?;
            if !metadata.is_file() {
                return Err(contract_violation_error(format!(
                    "selection evidence read target {} is not a regular file",
                    expected.display()
                )));
            }
            verify_descriptor_path(&handle, &expected, Some(root))?;
            let mut bytes = Vec::new();
            handle
                .read_to_end(&mut bytes)
                .map_err(|error| evidence_io_error("read", &expected, error))?;
            Ok(bytes)
        }

        /// Remove one child entry without following a symlink, then prove the
        /// entry is gone. Descriptor-relative on Linux.
        fn remove_file(&self, name: &str, root: &Path) -> Result<(), SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            match std::fs::symlink_metadata(&expected) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
                Err(error) => {
                    return Err(evidence_io_error("inspect removal target", &expected, error));
                }
                Ok(metadata) => {
                    if metadata.file_type().is_symlink() {
                        return Err(contract_violation_error(format!(
                            "selection evidence removal target {} is a symbolic link; refusing to follow it",
                            expected.display()
                        )));
                    }
                }
            }
            #[cfg(any(target_os = "linux", target_os = "android"))]
            {
                unlinkat(&self.handle, name, AtFlags::empty())
                    .map_err(|error| evidence_errno_error("remove", &expected, error))?;
            }
            #[cfg(not(any(target_os = "linux", target_os = "android")))]
            {
                std::fs::remove_file(&expected)
                    .map_err(|error| evidence_io_error("remove", &expected, error))?;
            }
            match std::fs::symlink_metadata(&expected) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
                Ok(_) => Err(contract_violation_error(format!(
                    "selection evidence removal of {} did not take effect",
                    expected.display()
                ))),
                Err(error) => Err(evidence_io_error("verify removal", &expected, error)),
            }
        }

        fn open_child(&self, name: &str, root: &Path) -> Result<Self, SearchError> {
            let expected = self.path.join(name);
            let handle = open_directory_handle(&self.child_path(name), &expected, Some(root))?;
            Ok(Self {
                path: expected,
                handle,
            })
        }

        /// Create a child directory; an existing entry is always an error and is
        /// never reused or overwritten.
        fn create_child_directory(&self, name: &str, root: &Path) -> Result<Self, SearchError> {
            let expected = self.path.join(name);
            match std::fs::create_dir(self.child_path(name)) {
                Ok(()) => {}
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                    return Err(invalid_configuration_error(format!(
                        "selection evidence directory {} already exists; it is never reused or overwritten",
                        expected.display()
                    )));
                }
                Err(error) => return Err(evidence_io_error("create directory", &expected, error)),
            }
            self.sync()?;
            self.open_child(name, root)
        }

        /// Create a child directory, returning `Ok(None)` when the name already
        /// exists. This is the atomic compare-and-create used by writer locks.
        fn try_create_child_directory(
            &self,
            name: &str,
            root: &Path,
        ) -> Result<Option<Self>, SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            match std::fs::create_dir(self.child_path(name)) {
                Ok(()) => {}
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => return Ok(None),
                Err(error) => return Err(evidence_io_error("create directory", &expected, error)),
            }
            self.sync()?;
            self.open_child(name, root).map(Some)
        }

        /// Open an existing child directory, or report `None` when it is absent.
        fn open_optional_child_directory(
            &self,
            name: &str,
            root: &Path,
        ) -> Result<Option<Self>, SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            match std::fs::symlink_metadata(&expected) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(None),
                Err(error) => Err(evidence_io_error("inspect child directory", &expected, error)),
                Ok(metadata) => {
                    if metadata.file_type().is_symlink() {
                        return Err(contract_violation_error(format!(
                            "selection evidence directory {} is a symbolic link",
                            expected.display()
                        )));
                    }
                    if !metadata.is_dir() {
                        return Err(contract_violation_error(format!(
                            "selection evidence path {} is not a directory",
                            expected.display()
                        )));
                    }
                    self.open_child(name, root).map(Some)
                }
            }
        }

        /// Remove an empty child directory by descriptor, then verify absence.
        fn remove_child_directory(
            &self,
            name: &str,
            _root: &Path,
        ) -> Result<(), SearchError> {
            checked_child_name(name)?;
            let expected = self.path.join(name);
            match std::fs::symlink_metadata(&expected) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
                Err(error) => {
                    return Err(evidence_io_error("inspect directory", &expected, error));
                }
                Ok(metadata) => {
                    if metadata.file_type().is_symlink() {
                        return Err(contract_violation_error(format!(
                            "selection evidence lock directory {} is a symbolic link",
                            expected.display()
                        )));
                    }
                    if !metadata.is_dir() {
                        return Err(contract_violation_error(format!(
                            "selection evidence lock path {} is not a directory",
                            expected.display()
                        )));
                    }
                }
            }
            #[cfg(any(target_os = "linux", target_os = "android"))]
            {
                unlinkat(&self.handle, name, AtFlags::REMOVEDIR)
                    .map_err(|error| evidence_errno_error("remove directory", &expected, error))?;
            }
            #[cfg(not(any(target_os = "linux", target_os = "android")))]
            {
                std::fs::remove_dir(&expected)
                    .map_err(|error| evidence_io_error("remove directory", &expected, error))?;
            }
            match std::fs::symlink_metadata(&expected) {
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
                Ok(_) => Err(contract_violation_error(format!(
                    "selection evidence removal of directory {} did not take effect",
                    expected.display()
                ))),
                Err(error) => Err(evidence_io_error("verify directory removal", &expected, error)),
            }
        }

        fn child_directory_or_create(&self, name: &str, root: &Path) -> Result<Self, SearchError> {
            let expected = self.path.join(name);
            match std::fs::symlink_metadata(&expected) {
                Ok(metadata) => {
                    if metadata.file_type().is_symlink() {
                        return Err(contract_violation_error(format!(
                            "selection evidence directory {} is a symbolic link",
                            expected.display()
                        )));
                    }
                    if !metadata.is_dir() {
                        return Err(invalid_configuration_error(format!(
                            "selection evidence path {} is not a directory",
                            expected.display()
                        )));
                    }
                    self.open_child(name, root)
                }
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                    self.create_child_directory(name, root)
                }
                Err(error) => Err(evidence_io_error("inspect directory", &expected, error)),
            }
        }

        /// Atomically move this staged directory to `final_path`.
        ///
        /// The rename is the publication point: the complete run directory
        /// appears at once or not at all. An existing target is refused before
        /// the rename, and afterwards the target is verified to be the same inode
        /// the descriptor already holds, so a concurrent replacement cannot be
        /// mistaken for this run's evidence. On Linux `rename(2)` replaces only
        /// an *empty* target directory; a target that holds evidence fails with
        /// `ENOTEMPTY` and is preserved.
        fn publish(
            &mut self,
            staging_parent_handle: &File,
            runs_handle: &File,
            final_path: &Path,
            root: &Path,
        ) -> Result<(), SearchError> {
            let staged_name = self
                .path
                .file_name()
                .and_then(|name| name.to_str())
                .ok_or_else(|| {
                    contract_violation_error(format!(
                        "selection evidence staging directory {} has no UTF-8 name",
                        self.path.display()
                    ))
                })?;
            let final_name = final_path
                .file_name()
                .and_then(|name| name.to_str())
                .ok_or_else(|| {
                    contract_violation_error(format!(
                        "selection evidence final directory {} has no UTF-8 name",
                        final_path.display()
                    ))
                })?;
            checked_child_name(staged_name)?;
            checked_child_name(final_name)?;
            match statat(runs_handle, final_name, AtFlags::SYMLINK_NOFOLLOW) {
                Ok(_) => {
                    return Err(invalid_configuration_error(format!(
                        "selection evidence run directory {} already exists; historical evidence overwrite is not allowed",
                        final_path.display()
                    )));
                }
                Err(error) if error == Errno::NOENT => {}
                Err(error) => {
                    return Err(evidence_errno_error(
                        "inspect run directory",
                        final_path,
                        error,
                    ));
                }
            }
            let staged = self
                .handle
                .metadata()
                .map_err(|error| evidence_io_error("inspect staged directory", &self.path, error))?;
            self.sync()?;
            // R35-05: both parents are durable around the rename. The staging
            // parent is the evidence root, and both rename names are resolved
            // against the held root descriptor, never the process CWD.
            staging_parent_handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync evidence root", root, error))?;
            runs_handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync runs directory", final_path, error))?;
            // Atomic no-replace publication (approved amendment A1). A plain
            // rename(2) can replace an empty target directory, so it is never
            // used for the final publish step.
            #[cfg(any(target_os = "linux", target_os = "android"))]
            {
                renameat_with(
                    staging_parent_handle,
                    staged_name,
                    runs_handle,
                    final_name,
                    RenameFlags::NOREPLACE,
                )
                .map_err(|error| match error {
                    Errno::EXIST | Errno::NOTEMPTY => invalid_configuration_error(format!(
                        "{SELECTION_EVIDENCE_CONFLICT}: selection evidence run directory {} already exists; no-replace publish refused to overwrite historical evidence",
                        final_path.display()
                    )),
                    Errno::NOSYS | Errno::INVAL => contract_violation_error(format!(
                        "selection evidence publish to {} requires renameat2(RENAME_NOREPLACE), which this kernel or filesystem does not provide ({error}); refusing to publish without atomic no-replace",
                        final_path.display()
                    )),
                    _ => evidence_errno_error("publish run directory", final_path, error),
                })?;
            }
            #[cfg(not(any(target_os = "linux", target_os = "android")))]
            {
                // A plain rename(2) can replace an empty directory, so this
                // platform has no atomic no-replace publication. The run fails
                // closed before any evidence is exposed.
                return Err(contract_violation_error(format!(
                    "selection evidence publish to {} requires renameat2(RENAME_NOREPLACE), which this platform does not provide; refusing to publish without atomic no-replace",
                    final_path.display()
                )));
            }
            let published = statat(runs_handle, final_name, AtFlags::SYMLINK_NOFOLLOW)
                .map_err(|error| evidence_errno_error("inspect published run directory", final_path, error))?;
            if FileType::from_raw_mode(published.st_mode) != FileType::Directory {
                return Err(contract_violation_error(format!(
                    "selection evidence publish target {} is not a directory",
                    final_path.display()
                )));
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt as _;
                if published.st_dev != staged.dev() || published.st_ino != staged.ino() {
                    return Err(contract_violation_error(format!(
                        "selection evidence publish of {} did not move the staged directory",
                        final_path.display()
                    )));
                }
            }
            verify_descriptor_path(&self.handle, final_path, Some(root))?;
            self.path = final_path.to_path_buf();
            staging_parent_handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync evidence root", root, error))?;
            runs_handle
                .sync_all()
                .map_err(|error| evidence_io_error("fsync runs directory", final_path, error))?;
            Ok(())
        }
    }

    /// Canonical terminal commit marker.
    ///
    /// The marker is the single durable commit point of a run. It is created
    /// last and with `create_new`; `evidence_complete` states whether every
    /// sibling run file was written before the marker, and `INCOMPLETE` states
    /// that the run was interrupted and must never be read as a success.
    ///
    /// ACD2 bump: the marker is written with the versioned 1.1.0 schema and
    /// domain and carries one extra nullable field, `event_payload_sha256`. The
    /// envelope document is unchanged (still exactly `schema`, `domain`,
    /// `receipt_sha256`); the payload digest is bound here, in the marker, which
    /// is written after the payload. Markers written before this change keep
    /// parsing through `TERMINAL_COMMIT_SET`.
    #[allow(clippy::too_many_arguments)]
    fn terminal_commit_document(
        token: [u8; 32],
        terminal_status: &str,
        evidence_complete: bool,
        receipt_sha256: Option<[u8; 32]>,
        ledger_sha256: Option<[u8; 32]>,
        envelope_sha256: Option<[u8; 32]>,
        event_payload_sha256: Option<[u8; 32]>,
        created_at: &str,
    ) -> CanonicalJson {
        json_object(vec![
            ("schema", json_text(TERMINAL_COMMIT_V2_SCHEMA)),
            ("domain", json_text(TERMINAL_COMMIT_V2_DOMAIN)),
            ("admission_token_sha256", json_hex(token)),
            ("terminal_status", json_text(terminal_status)),
            ("evidence_complete", json_bool(evidence_complete)),
            ("receipt_sha256", json_optional_hex(receipt_sha256)),
            ("ledger_sha256", json_optional_hex(ledger_sha256)),
            ("envelope_sha256", json_optional_hex(envelope_sha256)),
            (
                "event_payload_sha256",
                json_optional_hex(event_payload_sha256),
            ),
            ("created_at", json_text(created_at)),
        ])
    }

    /// Immutable external event payload.
    ///
    /// It holds exactly the external event fields that are known before the
    /// marker exists. `terminal_commit_sha256` and `event_id` are deliberately
    /// absent: the payload is written first, and the one-way derivation
    /// `event_id = sha256(token || marker_digest || status)` happens only after
    /// the marker has been verified, so the payload can never be circular.
    #[allow(clippy::too_many_arguments)]
    fn event_payload_document(
        event: &str,
        terminal_status: SelectionTerminalStatus,
        admission_token_sha256: [u8; 32],
        source_seed: [u8; 32],
        run_directory: Option<&Path>,
        stage: Option<SelectionStage>,
        error: Option<&SearchError>,
        partial_snapshot_sha256: Option<[u8; 32]>,
        ledger_payload_sha256: Option<[u8; 32]>,
        ledger_document_sha256: Option<[u8; 32]>,
        receipt_sha256: Option<[u8; 32]>,
        failure_reason: Option<&str>,
        created_at: &str,
    ) -> CanonicalJson {
        let entries: Vec<(&'static str, CanonicalJson)> = vec![
            ("event", json_text(event)),
            ("schema_id", json_text(EVENT_PAYLOAD_SCHEMA)),
            ("terminal_status", json_text(terminal_status.as_str())),
            ("admission_token_sha256", json_hex(admission_token_sha256)),
            ("source_seed", json_hex(source_seed)),
            (
                "run_directory",
                run_directory.map_or_else(json_null, |path| json_text(path_text(path))),
            ),
            (
                "failed_at_stage",
                stage.map_or_else(json_null, |value| json_text(value.as_str())),
            ),
            (
                "error_code",
                error.map_or_else(json_null, |value| {
                    json_text(selection_error_code_name(value.code()))
                }),
            ),
            (
                "error_message",
                error.map_or_else(json_null, |value| json_text(value.detail())),
            ),
            (
                "partial_snapshot_sha256",
                json_optional_hex(partial_snapshot_sha256),
            ),
            (
                "ledger_payload_sha256",
                json_optional_hex(ledger_payload_sha256),
            ),
            (
                "ledger_document_sha256",
                json_optional_hex(ledger_document_sha256),
            ),
            ("receipt_sha256", json_optional_hex(receipt_sha256)),
            (
                "failure_reason",
                failure_reason.map_or_else(json_null, |text| json_text(text)),
            ),
            ("created_at", json_text(created_at)),
        ];
        json_object(entries)
    }

    /// Write the immutable event payload into the staging directory and return
    /// its domain-separated digest. The write happens before the publish and
    /// therefore before the terminal marker.
    fn write_event_payload(
        paths: &SelectionRunPaths,
        value: &CanonicalJson,
    ) -> Result<(String, [u8; 32], FileIdentity), SearchError> {
        let text = canonical_text_or_error(value, "event payload")?;
        verify_document(
            DocumentFamily::EventPayload,
            &EVENT_PAYLOAD_SET,
            &text,
            "event payload",
        )?;
        let digest = selection_digest(EVENT_PAYLOAD_DOMAIN, text.as_bytes());
        let (_, identity) = paths.run_handle.create_file_verified(
            RUN_FILE_EVENT_PAYLOAD,
            &paths.root,
            text.as_bytes(),
        )?;
        Ok((text, digest, identity))
    }

    /// Approval digest bound into the claim: it names the exact provenance
    /// record (binary, source closure and both manifests) the owner approved
    /// for this lane, so a claim can never be replayed against another build.

    /// Digest of the transaction contract this binary implements.
    fn transaction_contract_digest() -> [u8; 32] {
        sha256_bytes(SELECTION_TRANSACTION_CONTRACT_ID.as_bytes())
    }

    fn read_persisted_event_payload(
        paths: &SelectionRunPaths,
    ) -> Result<Vec<u8>, SearchError> {
        paths
            .run_handle
            .read_file(RUN_FILE_EVENT_PAYLOAD, &paths.root)
    }

    /// Read the payload back from the run handle and prove it is the exact
    /// bytes the marker is about to bind. Any mismatch fails closed before the
    /// commit point, so the marker can never reference a payload that changed.
    fn read_verified_event_payload(
        paths: &SelectionRunPaths,
        expected_sha256: [u8; 32],
        expected_text: &str,
    ) -> Result<String, SearchError> {
        let bytes = read_persisted_event_payload(paths)?;
        let text = String::from_utf8(bytes).map_err(|_| {
            commit_state_unknown_error(format!(
                "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted event payload is not valid UTF-8; the run is not committed"
            ))
        })?;
        if text != expected_text {
            return Err(commit_state_unknown_error(format!(
                "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted event payload does not match the bytes that were written; the run is not committed"
            )));
        }
        let observed = parse_hex_digest(&selection_event_payload_sha256(text.as_bytes()));
        if observed != Some(expected_sha256) {
            return Err(commit_state_unknown_error(format!(
                "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted event payload digest does not match the digest the marker would bind; the run is not committed"
            )));
        }
        Ok(text)
    }

    /// Immutable per-token claim.
    ///
    /// The claim is stored under `runs/locks/`, never inside the run directory,
    /// so it survives the run and states that this admission token has already
    /// been spent even when the run directory is incomplete.
    #[allow(clippy::too_many_arguments)]
    fn claim_document(
        token: [u8; 32],
        approval_sha256: [u8; 32],
        contract_sha256: [u8; 32],
        run_id: &str,
        evidence_root: &Path,
        run_directory: &Path,
        owner_pid: u32,
        owner_process_start: &str,
        created_at: &str,
    ) -> CanonicalJson {
        json_object(vec![
            ("schema", json_text(CLAIM_SCHEMA)),
            ("domain", json_text(CLAIM_DOMAIN)),
            ("admission_token_sha256", json_hex(token)),
            ("approval_sha256", json_hex(approval_sha256)),
            ("contract_sha256", json_hex(contract_sha256)),
            ("run_id", json_text(run_id)),
            ("owner_pid", json_int(u64::from(owner_pid))),
            ("owner_process_start", json_text(owner_process_start)),
            ("evidence_root", json_text(path_text(evidence_root))),
            ("run_directory", json_text(path_text(run_directory))),
            ("created_at", json_text(created_at)),
        ])
    }

    /// Outcome of the claim step. `Existing` means the token was already
    /// claimed before this process, and no new run may be created for it.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    enum ClaimOutcome {
        Created,
        Existing,
    }

    fn claim_file_name(token: [u8; 32]) -> String {
        format!("{}{CLAIM_FILE_SUFFIX}", hex_digest(token))
    }

    /// Verify an existing claim without ever rewriting it.
    fn claim_approval_digest(text: &str) -> Option<[u8; 32]> {
        let parsed = CanonicalValidator::new(text.as_bytes())
            .validate(&CLAIM_SET)
            .ok()?;
        parse_hex_digest(top_level_text(&parsed.top_level, "approval_sha256").ok()?)
    }

    fn verify_existing_claim(
        text: &str,
        token: [u8; 32],
        approval_sha256: Option<[u8; 32]>,
        contract_sha256: [u8; 32],
        evidence_root: &Path,
        expected_run_directory: &Path,
    ) -> Result<(), ClaimVerificationError> {
        let parsed = CanonicalValidator::new(text.as_bytes())
            .validate(&CLAIM_SET)
            .map_err(|error| {
                claim_commit_state_unknown(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted token claim canonical json failed validation: {}; the claim is never overwritten and the token is not restarted",
                    error.detail()
                ))
            })?;
        let schema = top_level_text(&parsed.top_level, "schema")?;
        if schema != CLAIM_SCHEMA {
            return Err(claim_contract_violation(format!(
                "token claim schema {schema:?} is not {CLAIM_SCHEMA:?}"
            )));
        }
        let domain = top_level_text(&parsed.top_level, "domain")?;
        if domain != CLAIM_DOMAIN {
            return Err(claim_contract_violation(format!(
                "token claim domain {domain:?} is not {CLAIM_DOMAIN:?}"
            )));
        }
        let claimed_token = parse_hex_digest(top_level_text(
            &parsed.top_level,
            "admission_token_sha256",
        )?)
        .ok_or_else(|| {
            claim_contract_violation(
                "token claim admission_token_sha256 is not a 32-byte lowercase hex digest",
            )
        })?;
        if claimed_token != token {
            return Err(claim_contract_violation(format!(
                "token claim belongs to admission token {} and not to {}",
                hex_digest(claimed_token),
                hex_digest(token)
            )));
        }
        let claimed_approval = parse_hex_digest(top_level_text(
            &parsed.top_level,
            "approval_sha256",
        )?)
        .ok_or_else(|| {
            claim_commit_state_unknown(format!(
                "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted token claim approval_sha256 is not a 32-byte lowercase hex digest; the claim is never overwritten and the token is not restarted"
            ))
        })?;
        let claimed_contract = parse_hex_digest(top_level_text(
            &parsed.top_level,
            "contract_sha256",
        )?)
        .ok_or_else(|| {
            claim_commit_state_unknown(format!(
                "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted token claim contract_sha256 is not a 32-byte lowercase hex digest; the claim is never overwritten and the token is not restarted"
            ))
        })?;
        if claimed_contract != contract_sha256 {
            return Err(claim_commit_state_unknown(format!(
                "{SELECTION_COMMIT_STATE_UNKNOWN}: token claim binds transaction contract {} and not {}; the claim is never overwritten and the token is not restarted",
                hex_digest(claimed_contract),
                hex_digest(contract_sha256)
            )));
        }
        let claimed_root = top_level_text(&parsed.top_level, "evidence_root")?;
        if claimed_root != path_text(evidence_root) {
            return Err(claim_contract_violation(format!(
                "token claim evidence root {claimed_root:?} is not {:?}",
                path_text(evidence_root)
            )));
        }
        let claimed_run_directory = top_level_text(&parsed.top_level, "run_directory")?;
        if claimed_run_directory != path_text(expected_run_directory) {
            return Err(claim_contract_violation(format!(
                "token claim run directory {claimed_run_directory:?} is not {:?}",
                path_text(expected_run_directory)
            )));
        }
        if let Some(approval_sha256) = approval_sha256 {
            if claimed_approval != approval_sha256 {
                return Err(ClaimVerificationError::ApprovalConflict);
            }
        }
        Ok(())
    }

    enum ClaimVerificationError {
        ApprovalConflict,
        Other(SearchError),
        /// The claim file was opened and the write attempt failed before the
        /// directory fsync confirmed durability. The path may exist; the
        /// admission was not consumed and the token must not be restarted.
        Indeterminate(SearchError),
    }

    impl From<SearchError> for ClaimVerificationError {
        fn from(error: SearchError) -> Self {
            Self::Other(error)
        }
    }

    impl ClaimVerificationError {
        fn into_search_error(self) -> SearchError {
            match self {
                Self::ApprovalConflict => contract_violation_error(
                    "O24_CLAIM_APPROVAL_CONFLICT: token claim approval digest does not match",
                ),
                Self::Other(error) | Self::Indeterminate(error) => error,
            }
        }
    }

    fn claim_contract_violation(message: impl Into<String>) -> ClaimVerificationError {
        ClaimVerificationError::Other(contract_violation_error(message))
    }

    fn claim_commit_state_unknown(message: impl Into<String>) -> ClaimVerificationError {
        ClaimVerificationError::Other(commit_state_unknown_error(message))
    }

    /// EXIST is the only errno that proves the open never created the file.
    /// Every other failure may have left the path behind.
    fn claim_create_errno_conflict(error: Errno) -> bool {
        error == Errno::EXIST
    }

    fn claim_creation_indeterminate_error(path: &Path, error: &SearchError) -> SearchError {
        commit_state_unknown_error(format!(
            "{SELECTION_COMMIT_STATE_UNKNOWN}: token claim path {} may exist but the write did not reach a confirmed directory fsync: {}; the admission was not consumed and the token must not be restarted",
            path.display(),
            error.detail()
        ))
    }

    /// Create the immutable token claim under `runs/locks/`.
    ///
    /// The claim is written after the token lock is held and before any
    /// staging directory exists, so a token that reached the claim can never
    /// start a second run. The write is `create_new`; an existing claim is
    /// verified and reported as `Existing`, never overwritten.
    fn write_token_claim(
        locks: &PinnedDirectory,
        token: [u8; 32],
        run_id: &str,
        evidence_root: &Path,
        run_directory: &Path,
        approval_sha256: [u8; 32],
    ) -> Result<ClaimOutcome, ClaimVerificationError> {
        let contract_sha256 = transaction_contract_digest();
        let name = claim_file_name(token);
        let path = locks.path().join(&name);
        let mut observed_existing = false;
        match std::fs::symlink_metadata(&path) {
            Ok(metadata) if metadata.file_type().is_symlink() => {
                return Err(claim_contract_violation(format!(
                    "selection token claim {} is a symbolic link",
                    path.display()
                )));
            }
            Ok(metadata) if !metadata.is_file() => {
                return Err(invalid_configuration_error(format!(
                    "selection token claim {} is not a regular file",
                    path.display()
                ))
                .into());
            }
            Ok(_) => observed_existing = true,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(error) => {
                return Err(evidence_io_error("inspect token claim", &path, error).into());
            }
        }
        if observed_existing {
            let bytes = locks.read_file(&name, evidence_root)?;
            let text = std::str::from_utf8(&bytes).map_err(|error| {
                commit_state_unknown_error(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted token claim is not utf-8: {error}; the claim is never overwritten and the token is not restarted"
                ))
            })?;
            verify_existing_claim(text, token, Some(approval_sha256), contract_sha256, evidence_root, run_directory)?;
            return Ok(ClaimOutcome::Existing);
        }
        let owner_pid = std::process::id();
        let owner_process_start =
            process_start_ticks(owner_pid).unwrap_or_else(|| "unknown".to_owned());
        let document = claim_document(
            token,
            approval_sha256,
            contract_sha256,
            run_id,
            evidence_root,
            run_directory,
            owner_pid,
            &owner_process_start,
            &utc_now_rfc3339(),
        );
        let text = canonical_text_or_error(&document, "token claim")?;
        CanonicalValidator::new(text.as_bytes())
            .validate(&CLAIM_SET)
            .map_err(|error| {
                contract_violation_error(format!(
                    "token claim canonical json failed validation: {}",
                    error.detail()
                ))
            })?;
        match locks.create_file(&name, evidence_root, text.as_bytes()) {
            Ok(_) => Ok(ClaimOutcome::Created),
            // A concurrent writer won the `create_new` (EEXIST). The persisted
            // claim is authoritative and is only verified, never replaced.
            Err(NewFileError::Conflict(_)) => {
                let bytes = locks.read_file(&name, evidence_root)?;
                let text = std::str::from_utf8(&bytes).map_err(|decode_error| {
                    commit_state_unknown_error(format!(
                        "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted token claim is not utf-8: {decode_error}; the claim is never overwritten and the token is not restarted"
                    ))
                })?;
                verify_existing_claim(text, token, Some(approval_sha256), contract_sha256, evidence_root, run_directory)?;
                Ok(ClaimOutcome::Existing)
            }
            // `create_file` may have created the path and then failed at
            // write/fsync/directory-sync. The path is not proof of a durable
            // claim, so it must not be reported as Existing and the admission
            // must stay unconsumed. Re-entry is blocked only for as long as
            // that path remains; the failure makes no claim about durability.
            Err(NewFileError::Failed(error)) => match std::fs::symlink_metadata(&path) {
                Ok(_) => Err(ClaimVerificationError::Indeterminate(
                    claim_creation_indeterminate_error(&path, &error),
                )),
                Err(inspect_error) if inspect_error.kind() == std::io::ErrorKind::NotFound => {
                    Err(error.into())
                }
                Err(inspect_error) => Err(ClaimVerificationError::Indeterminate(
                    commit_state_unknown_error(format!(
                        "{SELECTION_COMMIT_STATE_UNKNOWN}: token claim path {} could not be inspected after creation failed ({inspect_error}): {}; the admission was not consumed and the token must not be restarted while the path remains",
                        path.display(),
                        error.detail()
                    )),
                )),
            },
        }
    }

    fn has_terminal_commit(directory: &Path) -> Result<bool, SearchError> {
        match std::fs::symlink_metadata(directory.join(TERMINAL_COMMIT_FILE)) {
            Ok(_) => Ok(true),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(false),
            Err(error) => Err(evidence_io_error(
                "inspect terminal commit",
                directory,
                error,
            )),
        }
    }

    /// Write the `INCOMPLETE` terminal marker into a run directory.
    ///
    /// Returns `true` when this call created the marker and `false` when the
    /// directory already carries one. The directory is opened with
    /// `O_NOFOLLOW|O_DIRECTORY` and the marker with `create_new`, so neither an
    /// existing marker nor a symlinked run directory is followed or overwritten.
    fn mark_directory_incomplete(
        directory: &Path,
        token: [u8; 32],
        root: &Path,
    ) -> Result<bool, SearchError> {
        match std::fs::symlink_metadata(directory) {
            Ok(metadata) => {
                if metadata.file_type().is_symlink() {
                    return Err(contract_violation_error(format!(
                        "selection evidence directory {} is a symbolic link",
                        directory.display()
                    )));
                }
                if !metadata.is_dir() {
                    return Err(invalid_configuration_error(format!(
                        "selection evidence path {} is not a directory",
                        directory.display()
                    )));
                }
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                return Err(evidence_io_error(
                    "inspect evidence directory",
                    directory,
                    error,
                ));
            }
            Err(error) => {
                return Err(evidence_io_error(
                    "inspect evidence directory",
                    directory,
                    error,
                ));
            }
        }
        if has_terminal_commit(directory)? {
            // A marker is never overwritten. It must still verify: an
            // unverifiable marker means the commit state is unknown, so the
            // recovery sweep reports COMMIT_STATE_UNKNOWN instead of silently
            // treating the directory as reusable.
            let pinned = PinnedDirectory::open(directory, root)?;
            let verified = read_terminal_commit(&pinned, root, None).map_err(|error| {
                commit_state_unknown_error(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: terminal commit in {} cannot be verified ({}); the marker is never overwritten and the token is not restarted",
                    directory.display(),
                    error.detail()
                ))
            })?;
            if verified.is_none() {
                return Err(commit_state_unknown_error(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: terminal commit in {} disappeared after it was detected; its commit state is unknown and it is never overwritten",
                    directory.display()
                )));
            }
            return Ok(false);
        }
        let pinned = PinnedDirectory::open(directory, root)?;
        let created_at = utc_now_rfc3339();
        let document = terminal_commit_document(
            token,
            INCOMPLETE_TERMINAL_STATUS,
            false,
            None,
            None,
            None,
            None,
            &created_at,
        );
        // P0-B: the INCOMPLETE marker goes through the same temp-file plus
        // no-replace hard-link publication as every other terminal commit, so a
        // reader never observes a partially written marker.
        match write_terminal_commit(&pinned, root, token, &document) {
            Ok(_) => Ok(true),
            Err(error) => {
                // A concurrent writer may have committed between the check and
                // the link; an existing marker is the only acceptable case.
                if has_terminal_commit(directory)? {
                    Ok(false)
                } else {
                    Err(error)
                }
            }
        }
    }

    fn hex_value(byte: u8) -> Option<u8> {
        match byte {
            b'0'..=b'9' => Some(byte - b'0'),
            b'a'..=b'f' => Some(byte - b'a' + 10),
            _ => None,
        }
    }

    fn parse_hex_digest(text: &str) -> Option<[u8; 32]> {
        let bytes = text.as_bytes();
        if bytes.len() != 64 {
            return None;
        }
        let mut digest = [0u8; 32];
        for index in 0..32 {
            let high = hex_value(bytes[index * 2])?;
            let low = hex_value(bytes[index * 2 + 1])?;
            digest[index] = (high << 4) | low;
        }
        Some(digest)
    }

    /// Whether a directory was modified recently enough to belong to an
    /// in-flight writer. Timestamps in the future are treated as recent.
    fn is_recent(metadata: &std::fs::Metadata) -> bool {
        let modified = match metadata.modified() {
            Ok(modified) => modified,
            Err(_) => return false,
        };
        match SystemTime::now().duration_since(modified) {
            Ok(age) => age.as_secs() < RECOVERY_GRACE_SECONDS,
            Err(_) => true,
        }
    }

    /// Scan one directory for unmaterialised runs and mark each one `INCOMPLETE`.
    fn collect_incomplete_runs(
        directory: &PinnedDirectory,
        root: &Path,
        locks: &PinnedDirectory,
        marked: &mut Vec<PathBuf>,
    ) -> Result<(), SearchError> {
        let entries = match std::fs::read_dir(directory.path()) {
            Ok(entries) => entries,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
            Err(error) => {
                return Err(evidence_io_error("read directory", directory.path(), error));
            }
        };
        let mut names: Vec<String> = Vec::new();
        for entry in entries {
            let entry = entry
                .map_err(|error| evidence_io_error("read directory entry", directory.path(), error))?;
            let file_name = entry.file_name();
            let name = match file_name.to_str() {
                Some(name) => name,
                None => continue,
            };
            if name == STAGING_DIRECTORY_NAME {
                continue;
            }
            names.push(name.to_owned());
        }
        names.sort();
        for name in names {
            let path = directory.path().join(&name);
            let metadata = match std::fs::symlink_metadata(&path) {
                Ok(metadata) => metadata,
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => continue,
                Err(error) => {
                    return Err(evidence_io_error("inspect run directory", &path, error));
                }
            };
            if metadata.file_type().is_symlink() || !metadata.is_dir() || is_recent(&metadata) {
                continue;
            }
            if has_terminal_commit(&path)? {
                continue;
            }
            let Some(token) = name.get(..64).and_then(parse_hex_digest) else {
                continue;
            };
            // R35-04: batch recovery obeys the same per-token kernel lock as a
            // normal initialisation. A live owner is skipped, never overwritten.
            let lock = match acquire_selection_lock(locks, token, "recovery")? {
                LockOutcome::Acquired { lock } => lock,
                LockOutcome::ActiveOwner { .. } => continue,
            };
            if mark_directory_incomplete(&path, token, root)? {
                marked.push(path);
            }
            drop(lock);
        }
        Ok(())
    }

    /// Directories below the staging parent whose names start with `prefix`.
    fn staging_entries(
        staging: &PinnedDirectory,
        prefix: &str,
    ) -> Result<Vec<PathBuf>, SearchError> {
        let mut paths: Vec<PathBuf> = Vec::new();
        let entries = match std::fs::read_dir(staging.path()) {
            Ok(entries) => entries,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(paths),
            Err(error) => {
                return Err(evidence_io_error(
                    "read staging directory",
                    staging.path(),
                    error,
                ));
            }
        };
        for entry in entries {
            let entry = entry.map_err(|error| {
                evidence_io_error("read staging directory entry", staging.path(), error)
            })?;
            let file_name = entry.file_name();
            let name = match file_name.to_str() {
                Some(name) => name,
                None => continue,
            };
            if !name.starts_with(prefix) {
                continue;
            }
            let path = staging.path().join(name);
            match std::fs::symlink_metadata(&path) {
                Ok(metadata) => {
                    if metadata.is_dir() && !metadata.file_type().is_symlink() {
                        paths.push(path);
                    }
                }
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
                Err(error) => {
                    return Err(evidence_io_error("inspect staging entry", &path, error));
                }
            }
        }
        paths.sort();
        Ok(paths)
    }

    /// Typed classification of the evidence an admission token left behind.
    ///
    /// The variants are the recovery contract; callers match on them and never
    /// parse error text, so an unverifiable marker can never be folded into an
    /// ordinary `RECOVERED_INCOMPLETE` result.
    #[derive(Debug)]
    enum TokenEvidenceRecovery {
        /// No evidence for the token existed; a new run may start.
        Absent,
        /// A verified terminal commit already exists; the run is never re-entered.
        Committed {
            status: SelectionTerminalStatus,
            terminal_sha256: [u8; 32],
        },
        /// Marker-less evidence exists and must be burned before reporting.
        Incomplete { details: Vec<String> },
        /// Terminal evidence exists but cannot be verified.
        Unknown { detail: String },
    }

    /// Parse the marker's terminal status into the typed enum.
    fn terminal_status_from_marker(text: &str) -> Result<SelectionTerminalStatus, SearchError> {
        match text {
            TERMINAL_STATUS_SUCCESS => Ok(SelectionTerminalStatus::Success),
            "FAILURE" => Ok(SelectionTerminalStatus::Failure),
            "CONTRACT_VIOLATION" => Ok(SelectionTerminalStatus::ContractViolation),
            "ABORTED" => Ok(SelectionTerminalStatus::Aborted),
            other => Err(contract_violation_error(format!(
                "terminal marker carries unknown terminal status {other:?}"
            ))),
        }
    }

    /// Read-only inspection of every piece of evidence the token left behind.
    ///
    /// Nothing is written here: a verified terminal commit is reported as
    /// `Committed` without a claim, an unverifiable marker as `Unknown`, and
    /// marker-less staging/run directories as `Incomplete`.
    fn inspect_token_evidence(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        directory: &Path,
    ) -> Result<TokenEvidenceRecovery, SearchError> {
        let staging = evidence_root.staging_parent_directory()?;
        let prefix = format!("{}-", hex_digest(admission_token_sha256));
        let mut details: Vec<String> = Vec::new();
        for path in staging_entries(&staging, &prefix)? {
            details.push(format!(
                "interrupted staged run {} has no terminal commit",
                path.display()
            ));
        }
        match std::fs::symlink_metadata(directory) {
            Ok(metadata) => {
                if metadata.file_type().is_symlink() {
                    return Err(contract_violation_error(format!(
                        "selection evidence run directory {} is a symbolic link",
                        directory.display()
                    )));
                }
                if !metadata.is_dir() {
                    return Err(invalid_configuration_error(format!(
                        "selection evidence run path {} is not a directory",
                        directory.display()
                    )));
                }
                if has_terminal_commit(directory)? {
                    let pinned = PinnedDirectory::open(directory, evidence_root.path())?;
                    return match read_terminal_commit(
                        &pinned,
                        evidence_root.path(),
                        Some(admission_token_sha256),
                    ) {
                        Ok(Some(commit)) if commit.status == INCOMPLETE_TERMINAL_STATUS => {
                            Ok(TokenEvidenceRecovery::Incomplete {
                                details: vec![format!(
                                    "published run {} already carries a verified INCOMPLETE terminal commit",
                                    directory.display()
                                )],
                            })
                        }
                        Ok(Some(commit)) => {
                            let status = terminal_status_from_marker(&commit.status)?;
                            Ok(TokenEvidenceRecovery::Committed {
                                status,
                                terminal_sha256: commit.sha256,
                            })
                        }
                        Ok(None) => Ok(TokenEvidenceRecovery::Unknown {
                            detail: format!(
                                "terminal commit in {} disappeared while it was inspected",
                                directory.display()
                            ),
                        }),
                        Err(error) => Ok(TokenEvidenceRecovery::Unknown {
                            detail: format!(
                                "terminal commit in {} cannot be verified: {}",
                                directory.display(),
                                error.detail()
                            ),
                        }),
                    };
                }
                details.push(format!(
                    "published run {} has no terminal commit",
                    directory.display()
                ));
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(error) => {
                return Err(evidence_io_error("inspect run directory", directory, error));
            }
        }
        if details.is_empty() {
            Ok(TokenEvidenceRecovery::Absent)
        } else {
            Ok(TokenEvidenceRecovery::Incomplete { details })
        }
    }

    /// Burn every marker-less piece of evidence the inspection classified as
    /// `Incomplete`. The token is never restarted; the historical directories
    /// keep their exact bytes and gain only an `INCOMPLETE` marker.
    fn burn_incomplete_evidence(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        directory: &Path,
    ) -> Result<(), SearchError> {
        let staging = evidence_root.staging_parent_directory()?;
        let prefix = format!("{}-", hex_digest(admission_token_sha256));
        for path in staging_entries(&staging, &prefix)? {
            mark_directory_incomplete(&path, admission_token_sha256, evidence_root.path())?;
        }
        if std::fs::symlink_metadata(directory).is_ok() {
            mark_directory_incomplete(directory, admission_token_sha256, evidence_root.path())?;
        }
        Ok(())
    }

    fn evidence_root_error(operation: &str, path: &Path, error: std::io::Error) -> SearchError {
        SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            format!(
                "selection evidence root {operation} failed for {}: {error}",
                path.display()
            ),
        )
    }

    fn evidence_io_error(operation: &str, path: &Path, error: std::io::Error) -> SearchError {
        SearchError::io(
            SearchErrorCode::InternalInvariant,
            format!(
                "selection evidence {operation} failed for {}: {error}",
                path.display()
            ),
        )
    }

    /// Map a `rustix` errno from a descriptor-relative open/unlink to a typed
    /// selection error. `EEXIST` is a conflict, never a silent replacement.
    #[cfg(any(target_os = "linux", target_os = "android"))]
    fn evidence_errno_error(operation: &str, path: &Path, error: Errno) -> SearchError {
        match error {
            Errno::EXIST => invalid_configuration_error(format!(
                "selection evidence path {} already exists; it is never reused or overwritten",
                path.display()
            )),
            Errno::LOOP => contract_violation_error(format!(
                "selection evidence path {} is a symbolic link; the no-follow open refused it",
                path.display()
            )),
            Errno::ISDIR | Errno::NOTDIR => contract_violation_error(format!(
                "selection evidence path {} has an unexpected file type ({error})",
                path.display()
            )),
            _ => evidence_io_error(operation, path, std::io::Error::from(error)),
        }
    }

    /// Reject child names that could escape the pinned descriptor.
    fn checked_child_name(name: &str) -> Result<(), SearchError> {
        if name.is_empty() || name == "." || name == ".." || name.contains('/') {
            return Err(contract_violation_error(format!(
                "selection evidence child name {name:?} is not a single path component"
            )));
        }
        Ok(())
    }

    // P0-C: per-token writer lock. The lock is a directory created with
    // `create_dir` (atomic no-replace). Its owner file names the writer's pid
    // and process start time so a stale lock is distinguishable from a live
    // one. The holder keeps the directory for the whole run and removes it on
    // clean exit; a stale recovery never reuses the token.

    #[derive(Clone, Debug, PartialEq, Eq)]
    struct LockOwner {
        pid: u32,
        process_start: String,
        token: [u8; 32],
        run_id: String,
        created_at: String,
    }

    impl LockOwner {
        fn render(&self) -> String {
            format!(
                "schema_id={}\npid={}\nprocess_start={}\ntoken={}\nrun_id={}\ncreated_at={}\n",
                LOCK_SCHEMA_ID,
                self.pid,
                self.process_start,
                hex_digest(self.token),
                self.run_id,
                self.created_at
            )
        }

        fn parse(text: &str) -> Result<Self, SearchError> {
            let mut schema_id: Option<&str> = None;
            let mut pid: Option<&str> = None;
            let mut process_start: Option<&str> = None;
            let mut token: Option<&str> = None;
            let mut run_id: Option<&str> = None;
            let mut created_at: Option<&str> = None;
            for line in text.lines() {
                let Some((key, value)) = line.split_once('=') else {
                    return Err(contract_violation_error(format!(
                        "selection token lock owner line {line:?} is not `key=value`"
                    )));
                };
                let slot = match key {
                    "schema_id" => &mut schema_id,
                    "pid" => &mut pid,
                    "process_start" => &mut process_start,
                    "token" => &mut token,
                    "run_id" => &mut run_id,
                    "created_at" => &mut created_at,
                    _ => {
                        return Err(contract_violation_error(format!(
                            "selection token lock owner carries unknown field {key:?}"
                        )));
                    }
                };
                if slot.replace(value).is_some() {
                    return Err(contract_violation_error(format!(
                        "selection token lock owner repeats field {key:?}"
                    )));
                }
            }
            let mut text_field = |name: &str, value: Option<&str>| -> Result<String, SearchError> {
                value.map(str::to_owned).ok_or_else(|| {
                    contract_violation_error(format!(
                        "selection token lock owner is missing field {name:?}"
                    ))
                })
            };
            let schema_id = text_field("schema_id", schema_id)?;
            if schema_id != LOCK_SCHEMA_ID {
                return Err(contract_violation_error(format!(
                    "selection token lock owner schema {schema_id:?} is not {LOCK_SCHEMA_ID:?}"
                )));
            }
            let pid_text = text_field("pid", pid)?;
            let pid = pid_text.parse::<u32>().map_err(|error| {
                contract_violation_error(format!(
                    "selection token lock owner pid {pid_text:?} is not a process id: {error}"
                ))
            })?;
            let process_start = text_field("process_start", process_start)?;
            if process_start.is_empty() || process_start == "unknown" {
                return Err(contract_violation_error(
                    "selection token lock owner process_start is not a live process fingerprint",
                ));
            }
            let token_text = text_field("token", token)?;
            let token = parse_hex_digest(&token_text).ok_or_else(|| {
                contract_violation_error(format!(
                    "selection token lock owner token {token_text:?} is not a 32-byte lowercase hex digest"
                ))
            })?;
            let run_id = text_field("run_id", run_id)?;
            let created_at = text_field("created_at", created_at)?;
            Ok(Self {
                pid,
                process_start,
                token,
                run_id,
                created_at,
            })
        }
    }

    /// Field 22 of `/proc/<pid>/stat`: the process start time in clock ticks.
    /// It changes across pid reuse, so pid plus start time names one process.
    fn process_start_ticks(pid: u32) -> Option<String> {
        let path = PathBuf::from(format!("/proc/{pid}/stat"));
        let text = std::fs::read_to_string(path).ok()?;
        let close = text.rfind(')')?;
        text[close + 1..]
            .split_whitespace()
            .nth(19)
            .map(str::to_owned)
    }

    /// `Some(true)` when the recorded process identity is alive, `Some(false)`
    /// when it is provably gone, `None` when the platform cannot tell.
    fn process_identity_is_live(pid: u32, process_start: &str) -> Option<bool> {
        if pid == 0 {
            return Some(false);
        }
        match process_start_ticks(pid) {
            Some(current) => Some(current == process_start),
            None => {
                if Path::new("/proc/self/stat").exists() {
                    Some(false)
                } else {
                    None
                }
            }
        }
    }

    fn unique_lock_suffix() -> String {
        static SEQUENCE: AtomicU64 = AtomicU64::new(1);
        let nanos = SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|elapsed| elapsed.as_nanos())
            .unwrap_or(0);
        format!(
            "{}-{nanos}-{}",
            std::process::id(),
            SEQUENCE.fetch_add(1, std::sync::atomic::Ordering::Relaxed)
        )
    }

    fn reclaim_directory_name() -> String {
        format!("{RECLAIM_DIRECTORY_PREFIX}{}", unique_lock_suffix())
    }

    fn duplicate_pinned(directory: &PinnedDirectory) -> Result<PinnedDirectory, SearchError> {
        let handle = directory
            .handle
            .try_clone()
            .map_err(|error| evidence_io_error("duplicate descriptor", directory.path(), error))?;
        Ok(PinnedDirectory {
            path: directory.path.clone(),
            handle,
        })
    }

    /// A held kernel `flock` on `runs/locks/<name>.flock`.
    ///
    /// The descriptor is kept open for the whole run: the kernel releases the
    /// lock when the last descriptor closes, so a crashed writer can never
    /// leave a lock that a later writer has to reclaim. The lock file itself is
    /// never unlinked, because unlinking a file another writer may still have
    /// open would let two writers hold "the same" lock on two different
    /// inodes. The recorded pid and process start time are diagnostics only:
    /// ownership is decided by the kernel lock, never by the record.
    struct SelectionLock {
        file: std::fs::File,
        path: PathBuf,
        owner: LockOwner,
    }

    impl SelectionLock {
        fn path(&self) -> &Path {
            &self.path
        }

        fn owner(&self) -> &LockOwner {
            &self.owner
        }
    }

    impl std::fmt::Debug for SelectionLock {
        fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            formatter
                .debug_struct("SelectionLock")
                .field("path", &self.path)
                .field("owner", &self.owner)
                .finish()
        }
    }

    impl Drop for SelectionLock {
        fn drop(&mut self) {
            // Closing `file` releases the kernel lock; the file stays in place.
        }
    }

    enum LockOutcome {
        Acquired { lock: SelectionLock },
        ActiveOwner {
            pid: u32,
            process_start: String,
        },
    }

    /// Open (creating when absent) the regular lock file under `runs/locks/`.
    ///
    /// A legacy PID/owner directory at the same path is a contract violation:
    /// the 1.1 lane is flock-only and never migrates or removes a directory
    /// lock automatically.
    fn open_lock_file(parent: &PinnedDirectory, name: &str) -> Result<std::fs::File, SearchError> {
        checked_child_name(name)?;
        let path = parent.child_path(name);
        let descriptor = openat(
            &parent.handle,
            name,
            OFlags::RDWR | OFlags::CREATE | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::RUSR | Mode::WUSR,
        )
        .map_err(|error| match error {
            Errno::ISDIR => contract_violation_error(format!(
                "selection token lock {} is a legacy directory lock; the 1.1 lane uses a kernel flock file and never migrates a directory lock",
                path.display()
            )),
            _ => evidence_errno_error("open selection token lock", &path, error),
        })?;
        let stat = rustix::fs::fstat(&descriptor)
            .map_err(|error| evidence_errno_error("stat selection token lock", &path, error))?;
        if rustix::fs::FileType::from_raw_mode(stat.st_mode) != rustix::fs::FileType::RegularFile {
            return Err(contract_violation_error(format!(
                "selection token lock {} is not a regular file",
                path.display()
            )));
        }
        Ok(std::fs::File::from(descriptor))
    }

    /// Best-effort read of the diagnostic owner record written under the lock.
    fn read_lock_owner(file: &std::fs::File) -> Option<LockOwner> {
        use std::io::Read as _;
        let mut handle = file;
        let mut text = String::new();
        handle.read_to_string(&mut text).ok()?;
        LockOwner::parse(&text).ok()
    }

    /// Overwrite the diagnostic owner record while the kernel lock is held.
    fn write_lock_owner(
        file: &std::fs::File,
        path: &Path,
        owner: &LockOwner,
    ) -> Result<(), SearchError> {
        use std::io::{Seek as _, SeekFrom, Write as _};
        let mut handle = file;
        handle
            .set_len(0)
            .and_then(|()| handle.seek(SeekFrom::Start(0)).map(|_| ()))
            .and_then(|()| handle.write_all(owner.render().as_bytes()))
            .and_then(|()| file.sync_all())
            .map_err(|error| evidence_io_error("write selection lock owner", path, error))
    }

    fn acquire_named_lock(
        parent: &PinnedDirectory,
        name: &str,
        token: [u8; 32],
        run_id: &str,
    ) -> Result<LockOutcome, SearchError> {
        let file_name = format!("{name}{LOCK_FILE_SUFFIX}");
        let file = open_lock_file(parent, &file_name)?;
        let path = parent.child_path(&file_name);
        match rustix::fs::flock(
            &file,
            rustix::fs::FlockOperation::NonBlockingLockExclusive,
        ) {
            Ok(()) => {}
            Err(error)
                if error == Errno::AGAIN || error == Errno::ACCESS || error == Errno::WOULDBLOCK =>
            {
                let observed = read_lock_owner(&file);
                return Ok(LockOutcome::ActiveOwner {
                    pid: observed.as_ref().map_or(0, |owner| owner.pid),
                    process_start: observed
                        .map_or_else(|| "unknown".to_owned(), |owner| owner.process_start),
                });
            }
            Err(error) => {
                return Err(evidence_errno_error(
                    "flock selection token lock",
                    &path,
                    error,
                ));
            }
        }
        let owner = LockOwner {
            pid: std::process::id(),
            process_start: process_start_ticks(std::process::id())
                .unwrap_or_else(|| "unknown".to_owned()),
            token,
            run_id: run_id.to_owned(),
            created_at: utc_now_rfc3339(),
        };
        write_lock_owner(&file, &path, &owner)?;
        Ok(LockOutcome::Acquired {
            lock: SelectionLock { file, path, owner },
        })
    }

    fn acquire_selection_lock(
        locks: &PinnedDirectory,
        token: [u8; 32],
        run_id: &str,
    ) -> Result<LockOutcome, SearchError> {
        let name = hex_digest(token);
        acquire_named_lock(locks, &name, token, run_id)
    }

    // P0-D: the external failure/terminal log is a projection of the durable
    // terminal commit. Every event carries a stable `event_id` so a recovery
    // pass can append a missing event exactly once.

    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum SelectionExternalLogStatus {
        /// The event was appended by this call.
        Appended,
        /// An event with the same id was already present; nothing was written.
        AlreadyPresent,
        /// The terminal commit is durable but the projection could not be
        /// written in this call. Recovery appends it later, once.
        Deferred,
        /// This result never attempted an external write.
        NotAttempted,
    }

    impl SelectionExternalLogStatus {
        #[must_use]
        pub fn as_str(self) -> &'static str {
            match self {
                Self::Appended => "APPENDED",
                Self::AlreadyPresent => "ALREADY_PRESENT",
                Self::Deferred => "DEFERRED",
                Self::NotAttempted => "NOT_ATTEMPTED",
            }
        }
    }

    /// Outcome of reconciling the external log against terminal commits.
    #[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
    pub struct SelectionExternalLogReconcileReport {
        pub examined: u64,
        pub appended: u64,
        pub already_present: u64,
        /// Cross-generation equivalents: one terminal already recorded under a
        /// different marker generation; no second row is written.
        pub equivalent: u64,
        /// Same token, different receipt or ledger reference. The existing row
        /// is preserved and the candidate is not written.
        pub conflict: u64,
        /// Same token, references insufficient to decide. The existing row is
        /// preserved and the candidate is not written.
        pub indeterminate: u64,
        /// The attempt could not be judged (lock held, torn tail, duplicates).
        pub deferred: u64,
    }

    impl SelectionExternalLogReconcileReport {
        #[must_use]
        pub fn is_complete(&self) -> bool {
            self.deferred == 0
        }

        /// Counts one judgement. `Appended` and the two duplicate classes stay
        /// in separate buckets so a zero is always a measured zero.
        pub fn record(&mut self, judgement: ExternalProjectionJudgement) {
            match judgement {
                ExternalProjectionJudgement::Appended => self.appended += 1,
                ExternalProjectionJudgement::SameIdDuplicate => self.already_present += 1,
                ExternalProjectionJudgement::CrossGenerationEquivalent => self.equivalent += 1,
                ExternalProjectionJudgement::Conflict => self.conflict += 1,
                ExternalProjectionJudgement::Indeterminate => self.indeterminate += 1,
                ExternalProjectionJudgement::Blocked
                | ExternalProjectionJudgement::TornTail
                | ExternalProjectionJudgement::ConflictingDuplicate => self.deferred += 1,
            }
        }
    }

    /// `sha256(token || terminal_commit_digest || terminal_status)`, exactly as
    /// the amendment specifies. The digest is lowercase hex; the status is the
    /// terminal marker's status string.
    fn external_event_id(token: [u8; 32], terminal_digest: &str, terminal_status: &str) -> String {
        let mut bytes = Vec::with_capacity(32 + terminal_digest.len() + terminal_status.len());
        bytes.extend_from_slice(&token);
        bytes.extend_from_slice(terminal_digest.as_bytes());
        bytes.extend_from_slice(terminal_status.as_bytes());
        hex_digest(sha256_bytes(&bytes))
    }

    /// Typed recovery outcome carried on a `SelectionFailure`, so callers can
    /// distinguish a blocked live owner from a recovered stale lock without a
    /// new `SearchErrorCode` variant (the A2 allowlist excludes `error.rs`).
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum SelectionLockOutcome {
        /// A live owner holds this admission token; no evidence was written.
        BlockedActiveOwner,
        /// A stale lock was reclaimed; the token is burned and never reused.
        RecoveredIncomplete,
    }

    impl SelectionLockOutcome {
        #[must_use]
        pub fn as_str(self) -> &'static str {
            match self {
                Self::BlockedActiveOwner => SELECTION_BLOCKED_ACTIVE_OWNER,
                Self::RecoveredIncomplete => SELECTION_RECOVERED_INCOMPLETE,
            }
        }
    }

    fn acquire_external_log_lock(
        evidence_root: &SelectionEvidenceRoot,
    ) -> Result<Option<SelectionLock>, SearchError> {
        let locks = evidence_root.locks_directory()?;
        match acquire_named_lock(&locks, EXTERNAL_LOG_LOCK_NAME, [0u8; 32], "external-log")? {
            LockOutcome::Acquired { lock } => Ok(Some(lock)),
            LockOutcome::ActiveOwner { .. } => Ok(None),
        }
    }

    /// Scanned view of the external log: every recorded event id plus whether
    /// the file ends with an unterminated record.
    struct ExternalLogScan {
        event_ids: BTreeSet<String>,
        events: BTreeMap<String, String>,
        /// Terminal records grouped by admission token, in log order. One run
        /// may project more than one generation, so the group decides identity.
        terminals: BTreeMap<String, Vec<ExternalTerminalRecord>>,
        duplicate_conflict: bool,
        torn_tail: bool,
    }

    fn parse_external_event_id(line: &str) -> Option<String> {
        let (_, rest) = line.split_once("\"event_id\":\"")?;
        let (id, _) = rest.split_once('"')?;
        if id.len() == 64 && is_lowercase_hex_digest(id) {
            Some(id.to_owned())
        } else {
            None
        }
    }

    /// Read the external log and classify it.
    ///
    /// A complete record without a readable `event_id` is corruption in the
    /// middle of the log: it is reported as `COMMIT_STATE_UNKNOWN` and never
    /// repaired or truncated. An unterminated final record is reported as a
    /// torn tail, which defers projection work instead of doubling an event.
    fn scan_external_log(
        evidence_root: &SelectionEvidenceRoot,
    ) -> Result<ExternalLogScan, SearchError> {
        let path = evidence_root.external_log_path();
        match std::fs::symlink_metadata(&path) {
            Ok(metadata) if metadata.is_file() => {}
            Ok(_) => {
                return Err(contract_violation_error(format!(
                    "external event log {} is not a regular file",
                    path.display()
                )));
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                return Ok(ExternalLogScan {
                    event_ids: BTreeSet::new(),
                    events: BTreeMap::new(),
                    terminals: BTreeMap::new(),
                    duplicate_conflict: false,
                    torn_tail: false,
                });
            }
            Err(error) => return Err(evidence_io_error("inspect external log", &path, error)),
        }
        let bytes = std::fs::read(&path)
            .map_err(|error| evidence_io_error("read external log", &path, error))?;
        let text = String::from_utf8(bytes).map_err(|_| {
            commit_state_unknown_error(format!(
                "{SELECTION_COMMIT_STATE_UNKNOWN}: external event log {} is not valid UTF-8; it is never truncated or repaired automatically",
                path.display()
            ))
        })?;
        let mut event_ids = BTreeSet::new();
        let mut events = BTreeMap::new();
        let mut terminals: BTreeMap<String, Vec<ExternalTerminalRecord>> = BTreeMap::new();
        let mut duplicate_conflict = false;
        let mut rest = text.as_str();
        while !rest.is_empty() {
            let Some(index) = rest.find('\n') else {
                return Ok(ExternalLogScan {
                    event_ids,
                    events,
                    terminals,
                    duplicate_conflict,
                    torn_tail: true,
                });
            };
            let line = &rest[..index];
            let Some(id) = parse_external_event_id(line) else {
                return Err(commit_state_unknown_error(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: external event log {} holds a malformed record before its final line; corruption in the middle of the log is never truncated or repaired",
                    path.display()
                )));
            };
            if let Some(existing) = events.get(&id) {
                if existing != line {
                    duplicate_conflict = true;
                }
            } else {
                if let Some(record) = external_terminal_record(line, &id) {
                    terminals
                        .entry(record.token.clone())
                        .or_default()
                        .push(record);
                }
                events.insert(id.clone(), line.to_owned());
            }
            event_ids.insert(id);
            rest = &rest[index + 1..];
        }
        Ok(ExternalLogScan {
            event_ids,
            events,
            terminals,
            duplicate_conflict,
            torn_tail: false,
        })
    }

    /// Three-state view of one external-log field: absent, JSON null, or a
    /// string value. A missing reference is distinct from an explicit null,
    /// because only an absent reference makes the identity indeterminate.
    #[derive(Clone, Debug, PartialEq, Eq)]
    enum ExternalField {
        Missing,
        Null,
        Value(String),
    }

    fn external_field(line: &str, key: &str) -> ExternalField {
        let marker = format!("\"{key}\":");
        let Some(index) = line.find(&marker) else {
            return ExternalField::Missing;
        };
        let rest = &line[index + marker.len()..];
        if rest.starts_with("null") {
            return ExternalField::Null;
        }
        let Some(rest) = rest.strip_prefix('"') else {
            return ExternalField::Missing;
        };
        let Some(end) = rest.find('"') else {
            return ExternalField::Missing;
        };
        ExternalField::Value(rest[..end].to_owned())
    }

    /// One terminal record read back from the external log.
    #[derive(Clone, Debug, PartialEq, Eq)]
    struct ExternalTerminalRecord {
        event_id: String,
        token: String,
        terminal_status: String,
        receipt_sha256: ExternalField,
        ledger_sha256: ExternalField,
    }

    fn external_terminal_record(line: &str, event_id: &str) -> Option<ExternalTerminalRecord> {
        let ExternalField::Value(token) = external_field(line, "admission_token_sha256") else {
            return None;
        };
        let ExternalField::Value(terminal_status) = external_field(line, "terminal_status") else {
            return None;
        };
        let ledger_sha256 = match external_field(line, "ledger_document_sha256") {
            ExternalField::Missing => external_field(line, "ledger_sha256"),
            found => found,
        };
        Some(ExternalTerminalRecord {
            event_id: event_id.to_owned(),
            token,
            terminal_status,
            receipt_sha256: external_field(line, "receipt_sha256"),
            ledger_sha256,
        })
    }

    /// R53E contract 2: two generations derive different `event_id`s for the
    /// same terminal commit, so identity is decided on the terminal fields, not
    /// on the id. The log is never rewritten; a differing reference keeps the
    /// existing row and is reported instead.
    #[derive(Clone, Debug, PartialEq, Eq)]
    enum ExternalIdentityJudgement {
        Equivalent { event_id: String },
        Conflict { event_id: String, reason: String },
        Indeterminate { event_id: String, reason: String },
    }

    fn external_identity_judgement(
        existing: &[ExternalTerminalRecord],
        candidate: &ExternalTerminalRecord,
    ) -> Option<ExternalIdentityJudgement> {
        let mut equivalent = None;
        let mut indeterminate = None;
        let mut conflict = None;
        for record in existing {
            if record.event_id == candidate.event_id {
                continue;
            }
            let judgement = compare_external_identity(record, candidate);
            match judgement {
                ExternalIdentityJudgement::Conflict { .. } => {
                    if conflict.is_none() {
                        conflict = Some(judgement);
                    }
                }
                ExternalIdentityJudgement::Indeterminate { .. } => {
                    if indeterminate.is_none() {
                        indeterminate = Some(judgement);
                    }
                }
                ExternalIdentityJudgement::Equivalent { .. } => {
                    if equivalent.is_none() {
                        equivalent = Some(judgement);
                    }
                }
            }
        }
        conflict.or(indeterminate).or(equivalent)
    }

    fn compare_external_identity(
        existing: &ExternalTerminalRecord,
        candidate: &ExternalTerminalRecord,
    ) -> ExternalIdentityJudgement {
        let event_id = existing.event_id.clone();
        if existing.terminal_status != candidate.terminal_status {
            return ExternalIdentityJudgement::Conflict {
                event_id,
                reason: format!(
                    "terminal status differs ({} vs {})",
                    existing.terminal_status, candidate.terminal_status
                ),
            };
        }
        let mut indeterminate = None;
        for (name, left, right) in [
            (
                "receipt_sha256",
                &existing.receipt_sha256,
                &candidate.receipt_sha256,
            ),
            (
                "ledger_sha256",
                &existing.ledger_sha256,
                &candidate.ledger_sha256,
            ),
        ] {
            match (left, right) {
                (ExternalField::Missing, _) | (_, ExternalField::Missing) => {
                    if indeterminate.is_none() {
                        indeterminate = Some(format!(
                            "{name} is absent from one generation, so the two records cannot be compared"
                        ));
                    }
                }
                (ExternalField::Value(left), ExternalField::Value(right)) if left != right => {
                    return ExternalIdentityJudgement::Conflict {
                        event_id,
                        reason: format!("{name} differs ({left} vs {right})"),
                    };
                }
                (ExternalField::Value(_), ExternalField::Null)
                | (ExternalField::Null, ExternalField::Value(_)) => {
                    return ExternalIdentityJudgement::Conflict {
                        event_id,
                        reason: format!("{name} is a digest in one generation and null in the other"),
                    };
                }
                _ => {}
            }
        }
        match indeterminate {
            Some(reason) => ExternalIdentityJudgement::Indeterminate { event_id, reason },
            None => ExternalIdentityJudgement::Equivalent { event_id },
        }
    }

    fn canonical_value_of_top_level(value: &TopLevelValue) -> CanonicalJson {
        match value {
            TopLevelValue::Text(text) => CanonicalJson::Text(text.clone()),
            TopLevelValue::Bool(flag) => CanonicalJson::Boolean(*flag),
            TopLevelValue::Null => CanonicalJson::Null,
        }
    }

    /// Build the external log line from the persisted `event-payload.json`
    /// bytes, so the first append and every reconcile append are projections of
    /// the same durable payload instead of two separately built documents.
    fn external_event_line_from_payload(
        payload_text: &str,
        terminal_commit_sha256: [u8; 32],
        event_id: &str,
    ) -> Result<String, SearchError> {
        let parsed = verify_document(
            DocumentFamily::EventPayload,
            &EVENT_PAYLOAD_SET,
            payload_text,
            "event payload",
        )?;
        let mut fields: BTreeMap<String, CanonicalJson> = BTreeMap::new();
        for (name, value) in &parsed.top_level {
            fields.insert(name.clone(), canonical_value_of_top_level(value));
        }
        fields.insert(
            "terminal_commit_sha256".to_owned(),
            json_hex(terminal_commit_sha256),
        );
        fields.insert("event_id".to_owned(), json_text(event_id));
        canonical_text_or_error(&CanonicalJson::Object(fields), "external terminal")
    }

    /// Append one external event under the log lock, unless an event with the
    /// same id already exists. Returns the projection status; a failure never
    /// changes the terminal result of the run.
    fn append_external_event_once(
        evidence_root: &SelectionEvidenceRoot,
        event_text: &str,
        event_id: &str,
    ) -> (SelectionExternalLogStatus, Option<SearchError>) {
        let outcome = judge_external_append(evidence_root, event_text, event_id);
        (outcome.status, outcome.error)
    }

    /// Classifies one projection attempt. Reports and counters consume this
    /// judgement, never the error text, so wording changes cannot move counts.
    fn judge_external_append(
        evidence_root: &SelectionEvidenceRoot,
        event_text: &str,
        event_id: &str,
    ) -> ExternalProjectionOutcome {
        let deferred = |judgement: ExternalProjectionJudgement, error: SearchError| {
            ExternalProjectionOutcome {
                status: SelectionExternalLogStatus::Deferred,
                judgement,
                error: Some(error),
            }
        };
        let lock = match acquire_external_log_lock(evidence_root) {
            Ok(Some(lock)) => lock,
            Ok(None) => {
                return deferred(
                    ExternalProjectionJudgement::Blocked,
                    SearchError::new(
                        SearchErrorCode::InvalidConfiguration,
                        format!(
                            "{SELECTION_BLOCKED_ACTIVE_OWNER}: external log append deferred; a live writer holds the log lock"
                        ),
                    ),
                );
            }
            Err(error) => return deferred(ExternalProjectionJudgement::Blocked, error),
        };
        let _lock = lock;
        let scan = match scan_external_log(evidence_root) {
            Ok(scan) => scan,
            Err(error) => return deferred(ExternalProjectionJudgement::Blocked, error),
        };
        if scan.torn_tail {
            return deferred(
                ExternalProjectionJudgement::TornTail,
                commit_state_unknown_error(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: external event log {} ends with a torn record; the tail is never truncated, so the append is deferred instead of doubling the event",
                    evidence_root.external_log_path().display()
                )),
            );
        }
        if scan.duplicate_conflict {
            return deferred(
                ExternalProjectionJudgement::ConflictingDuplicate,
                commit_state_unknown_error(format!(
                    "{SELECTION_COMMIT_STATE_UNKNOWN}: external event log {} holds conflicting duplicate event ids; the log is never rewritten",
                    evidence_root.external_log_path().display()
                )),
            );
        }
        // A same-id record with different bytes is log corruption and outranks
        // every dedupe judgement.
        if let Some(existing) = scan.events.get(event_id) {
            if existing != event_text {
                return deferred(
                    ExternalProjectionJudgement::ConflictingDuplicate,
                    commit_state_unknown_error(format!(
                        "{SELECTION_COMMIT_STATE_UNKNOWN}: external event {event_id} already exists with a different payload; the log is never rewritten"
                    )),
                );
            }
        }
        // Identity is judged across generations before any early return, so a
        // conflict on another record for the same token is never hidden.
        if let Some(candidate) = external_terminal_record(event_text, event_id) {
            let existing = scan
                .terminals
                .get(&candidate.token)
                .map_or(&[][..], Vec::as_slice);
            match external_identity_judgement(existing, &candidate) {
                Some(ExternalIdentityJudgement::Conflict { event_id, reason }) => {
                    return deferred(
                        ExternalProjectionJudgement::Conflict,
                        commit_state_unknown_error(format!(
                            "{SELECTION_COMMIT_STATE_UNKNOWN}: external event log already holds terminal event {event_id} for admission token {} with a conflicting identity ({reason}); the existing record is preserved and the log is never rewritten",
                            candidate.token
                        )),
                    );
                }
                Some(ExternalIdentityJudgement::Indeterminate { event_id, reason }) => {
                    return deferred(
                        ExternalProjectionJudgement::Indeterminate,
                        commit_state_unknown_error(format!(
                            "{SELECTION_COMMIT_STATE_UNKNOWN}: external event log already holds terminal event {event_id} for admission token {} and its identity cannot be determined ({reason}); the existing record is preserved and the log is never rewritten",
                            candidate.token
                        )),
                    );
                }
                Some(ExternalIdentityJudgement::Equivalent { .. }) => {
                    return ExternalProjectionOutcome {
                        status: SelectionExternalLogStatus::AlreadyPresent,
                        judgement: ExternalProjectionJudgement::CrossGenerationEquivalent,
                        error: None,
                    };
                }
                None => {}
            }
        }
        if scan.event_ids.contains(event_id) {
            return ExternalProjectionOutcome {
                status: SelectionExternalLogStatus::AlreadyPresent,
                judgement: ExternalProjectionJudgement::SameIdDuplicate,
                error: None,
            };
        }
        match evidence_root.append_external(format!("{event_text}\n").as_bytes()) {
            Ok(()) => ExternalProjectionOutcome {
                status: SelectionExternalLogStatus::Appended,
                judgement: ExternalProjectionJudgement::Appended,
                error: None,
            },
            Err(error) => deferred(ExternalProjectionJudgement::Blocked, error),
        }
    }

    /// Structured outcome of one external projection attempt.
    #[derive(Clone, Debug)]
    pub struct ExternalProjectionOutcome {
        pub status: SelectionExternalLogStatus,
        pub judgement: ExternalProjectionJudgement,
        pub error: Option<SearchError>,
    }

    /// Why a projection attempt ended the way it did.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum ExternalProjectionJudgement {
        /// The record was appended to the log.
        Appended,
        /// The same event id already exists with identical bytes.
        SameIdDuplicate,
        /// A different generation already recorded the same terminal.
        CrossGenerationEquivalent,
        /// Another record for the token has the same id but a different
        /// receipt or ledger reference.
        Conflict,
        /// Another record for the token lacks the references needed to decide.
        Indeterminate,
        /// The log lock or the log itself could not be used.
        Blocked,
        /// The log ends with an unterminated record; it is never truncated.
        TornTail,
        /// The log already holds conflicting duplicates for this event id.
        ConflictingDuplicate,
    }

    // P0-B: the terminal commit is the single durable commit point. It is
    // written as a synced temporary file and published with a no-replace hard
    // link, so a reader either sees no marker or a complete marker.

    struct VerifiedTerminalCommit {
        sha256: [u8; 32],
        status: String,
        evidence_complete: bool,
        token: [u8; 32],
        receipt_sha256: Option<[u8; 32]>,
        ledger_sha256: Option<[u8; 32]>,
        envelope_sha256: Option<[u8; 32]>,
        /// Bound external event payload digest. It is always `None` for a
        /// legacy 1.0 marker and always `Some` for a complete 1.1 SUCCESS
        /// marker.
        event_payload_sha256: Option<[u8; 32]>,
        created_at: String,
    }

    /// Marker dialect accepted by the reader. The 1.1 marker is a strict
    /// superset of the legacy 1.0 marker, so the reader tries 1.1 first and
    /// falls back to 1.0; legacy markers keep parsing and keep referencing
    /// their unchanged envelope.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    enum TerminalMarkerVersion {
        /// `1.0.0-a2-merged` marker: nine fields, no event payload binding.
        Legacy,
        /// `1.1.0-acd2` marker: ten fields, binds the external event payload.
        Acd2,
    }

    impl TerminalMarkerVersion {
        const fn schema(self) -> &'static str {
            match self {
                Self::Legacy => TERMINAL_COMMIT_SCHEMA_ID,
                Self::Acd2 => TERMINAL_COMMIT_V2_SCHEMA,
            }
        }

        const fn domain(self) -> &'static str {
            match self {
                Self::Legacy => TERMINAL_COMMIT_DOMAIN,
                Self::Acd2 => TERMINAL_COMMIT_V2_DOMAIN,
            }
        }
    }

    fn optional_digest_text(
        parsed: &ParsedDocument,
        name: &str,
    ) -> Result<Option<String>, SearchError> {
        match parsed.top_level.get(name) {
            Some(TopLevelValue::Text(value)) => Ok(Some(value.clone())),
            Some(TopLevelValue::Null) => Ok(None),
            Some(_) => Err(contract_violation_error(format!(
                "canonical field {name} must be text or null"
            ))),
            None => Err(contract_violation_error(format!(
                "canonical field {name} is missing from the captured terminal fields"
            ))),
        }
    }

    /// R35-07: verify the complete stored DAG against the exact marker that is
    /// about to be published. The marker is validated and parsed with the same
    /// machinery the reader uses, so a run that would not verify after the
    /// commit never reaches the commit point.
    fn verify_dag_before_commit(
        paths: &SelectionRunPaths,
        document: &CanonicalJson,
    ) -> Result<(), SearchError> {
        let text = canonical_text_or_error(document, "terminal commit")?;
        let parsed = verify_document(
            DocumentFamily::TerminalCommit,
            &TERMINAL_COMMIT_V2_SET,
            &text,
            "terminal commit",
        )?;
        if !marker_declares(&parsed, TerminalMarkerVersion::Acd2)? {
            return Err(contract_violation_error(
                "a written terminal commit must declare the 1.1 schema and domain",
            ));
        }
        let token_text = top_level_text(&parsed.top_level, "admission_token_sha256")?;
        let token = parse_hex_digest(token_text).ok_or_else(|| {
            contract_violation_error("terminal commit token is not a 32-byte hex digest")
        })?;
        if token != paths.token {
            return Err(contract_violation_error(
                "a written terminal commit belongs to a different token",
            ));
        }
        let status = top_level_text(&parsed.top_level, "terminal_status")?;
        if status == INCOMPLETE_TERMINAL_STATUS {
            if matches!(parsed.top_level.get("evidence_complete"), Some(TopLevelValue::Bool(true))) {
                return Err(contract_violation_error(
                    "an INCOMPLETE terminal commit cannot declare evidence_complete=true",
                ));
            }
            return verify_terminal_commit_references(
                &paths.run_handle,
                &paths.root,
                &parsed,
                TerminalMarkerVersion::Acd2,
            );
        }
        if !matches!(status, "SUCCESS" | "FAILURE" | "CONTRACT_VIOLATION" | "ABORTED")
        {
            return Err(contract_violation_error(format!(
                "a written terminal commit has non-terminal status {status:?}"
            )));
        }
        if optional_digest_text(&parsed, "event_payload_sha256")?.is_none() {
            return Err(contract_violation_error(
                "a written ACD2 terminal commit must bind a persisted event payload",
            ));
        }
        verify_terminal_commit_references(
            &paths.run_handle,
            &paths.root,
            &parsed,
            TerminalMarkerVersion::Acd2,
        )
    }

    fn read_document_text(
        directory: &PinnedDirectory,
        root: &Path,
        name: &str,
        label: &str,
    ) -> Result<Option<String>, SearchError> {
        let path = directory.path().join(name);
        match std::fs::symlink_metadata(&path) {
            Ok(metadata) if metadata.file_type().is_symlink() => {
                return Err(contract_violation_error(format!(
                    "{label} {} is a symbolic link",
                    path.display()
                )));
            }
            Ok(metadata) if !metadata.is_file() => {
                return Err(contract_violation_error(format!(
                    "{label} {} is not a regular file",
                    path.display()
                )));
            }
            Ok(_) => {}
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(evidence_io_error("inspect document", &path, error)),
        }
        let bytes = directory.read_file(name, root)?;
        let text = std::str::from_utf8(&bytes).map_err(|error| {
            contract_violation_error(format!("{label} {} is not utf-8: {error}", path.display()))
        })?;
        // The failure ledger is persisted with a trailing newline; its canonical
        // digest is taken over the document text itself.
        Ok(Some(text.strip_suffix('\n').unwrap_or(text).to_owned()))
    }

    /// Read one document the marker binds, verify its schema and framed digest,
    /// and return the parsed document so callers can cross-check references
    /// without reading (and hashing) the same bytes a second time.
    fn read_bound_terminal_document(
        directory: &PinnedDirectory,
        root: &Path,
        marker: &ParsedDocument,
        field: &str,
        file: &str,
        domain: &str,
        family: DocumentFamily,
        set: &FieldSet,
    ) -> Result<Option<ParsedDocument>, SearchError> {
        let Some(expected) = optional_digest_text(marker, field)? else {
            return Ok(None);
        };
        let Some(text) = read_document_text(directory, root, file, field)? else {
            return Err(contract_violation_error(format!(
                "terminal commit references {field} but {file} is missing from {}",
                directory.path().display()
            )));
        };
        let parsed = verify_document(family, set, &text, file)?;
        let actual = hex_digest(selection_digest(domain, text.as_bytes()));
        if actual != expected {
            return Err(contract_violation_error(format!(
                "terminal commit {field} does not match the persisted {file}"
            )));
        }
        Ok(Some(parsed))
    }

    fn require_reference_agreement(
        left: Option<&str>,
        right: Option<&str>,
        left_label: &str,
        right_label: &str,
        field: &str,
    ) -> Result<(), SearchError> {
        match (left, right) {
            (Some(left), Some(right)) if left != right => {
                Err(contract_violation_error(format!(
                    "{left_label} {field} {left} does not match {right_label} {field} {right}"
                )))
            }
            (Some(_), None) | (None, Some(_)) => Err(contract_violation_error(format!(
                "{left_label} and {right_label} must agree on {field} presence"
            ))),
            _ => Ok(()),
        }
    }

    fn require_terminal_document_identity(
        document: &ParsedDocument,
        label: &str,
        status: &str,
        token: &str,
    ) -> Result<(), SearchError> {
        let document_status = top_level_text(&document.top_level, "terminal_status")?;
        if document_status != status {
            return Err(contract_violation_error(format!(
                "{label} terminal_status {document_status:?} does not match the marker status {status:?}"
            )));
        }
        let document_token = top_level_text(&document.top_level, "admission_token_sha256")?;
        if document_token != token {
            return Err(contract_violation_error(format!(
                "{label} admission_token_sha256 does not match the marker token"
            )));
        }
        Ok(())
    }


    /// Reject a metadata document whose frozen schema, domain, or admission
    /// token does not identify the same execution as the terminal marker.
    fn require_metadata_semantics(
        metadata: &ParsedDocument,
        token: &str,
    ) -> Result<(), SearchError> {
        let schema = top_level_text(&metadata.top_level, "schema")?;
        if schema != METADATA_SCHEMA {
            return Err(contract_violation_error(format!(
                "metadata schema {schema:?} does not match the frozen metadata schema"
            )));
        }
        let domain = top_level_text(&metadata.top_level, "domain")?;
        if domain != METADATA_DOMAIN {
            return Err(contract_violation_error(format!(
                "metadata domain {domain:?} does not match the frozen metadata domain"
            )));
        }
        let metadata_token = top_level_text(&metadata.top_level, "admission_token_sha256")?;
        if metadata_token != token {
            return Err(contract_violation_error(
                "metadata admission_token_sha256 does not match the terminal marker token",
            ));
        }
        Ok(())
    }

    /// Require every execution-identity field in metadata to equal the value
    /// carried by the receipt or ledger that binds it. A digest match alone only
    /// proves that the stored bytes are the ones the parent names; it does not
    /// prove that those bytes describe the same run.
    fn require_metadata_matches(
        metadata: &ParsedDocument,
        reference: &ParsedDocument,
        reference_label: &str,
    ) -> Result<(), SearchError> {
        for field in [
            "coordinates_sha256",
            "admission_token_sha256",
            "binary_sha256",
            "source_closure_sha256",
            "feature_manifest_sha256",
            "search_input_sha256",
            "source_seed",
            "config_sha256",
            "encoder_manifest_sha256",
        ] {
            let expected = optional_digest_text(reference, field)?.ok_or_else(|| {
                contract_violation_error(format!(
                    "{reference_label} must bind {field} when it binds metadata"
                ))
            })?;
            let actual = top_level_text(&metadata.top_level, field)?;
            if actual != expected {
                return Err(contract_violation_error(format!(
                    "metadata {field} {actual} does not match {reference_label} {field} {expected}"
                )));
            }
        }
        Ok(())
    }

    /// Resolve an execution-identity field that both the receipt and the ledger
    /// must agree on, for comparison with the partial snapshot header.
    fn common_provenance(
        receipt: &Option<ParsedDocument>,
        ledger: &Option<ParsedDocument>,
        field: &str,
    ) -> Result<Option<[u8; 32]>, SearchError> {
        let receipt_value = match receipt {
            Some(document) => optional_digest_text(document, field)?,
            None => None,
        };
        let ledger_value = match ledger {
            Some(document) => optional_digest_text(document, field)?,
            None => None,
        };
        let value = match (receipt_value, ledger_value) {
            (Some(receipt), Some(ledger)) if receipt != ledger => {
                return Err(contract_violation_error(format!(
                    "terminal receipt {field} {receipt} does not match terminal ledger {field} {ledger}"
                )));
            }
            (Some(receipt), _) => Some(receipt),
            (None, Some(ledger)) => Some(ledger),
            (None, None) => None,
        };
        let Some(value) = value else {
            return Ok(None);
        };
        parse_hex_digest(&value).map(Some).ok_or_else(|| {
            contract_violation_error(format!(
                "terminal evidence {field} is not a 32-byte lowercase hex digest"
            ))
        })
    }

    /// Verify the cross-document references of a terminal commit against the
    /// documents that actually exist on disk.
    ///
    /// The marker is the only node allowed to select which documents exist:
    /// every non-null marker reference is read, schema-checked, hashed from the
    /// same bytes that produced its content, and every cross-reference between
    /// the receipt, ledger, envelope and ACD2 payload is required to agree.
    /// Absence, `null` and a digest are three distinct states throughout.
    fn verify_terminal_commit_references(
        directory: &PinnedDirectory,
        root: &Path,
        parsed: &ParsedDocument,
        version: TerminalMarkerVersion,
    ) -> Result<(), SearchError> {
        let status = top_level_text(&parsed.top_level, "terminal_status")?;
        let success = status == TERMINAL_STATUS_SUCCESS;
        let marker_token = top_level_text(&parsed.top_level, "admission_token_sha256")?;
        let token = parse_hex_digest(marker_token).ok_or_else(|| {
            contract_violation_error("terminal commit admission_token_sha256 is not a hex digest")
        })?;
        let marker_ledger = optional_digest_text(parsed, "ledger_sha256")?;
        let marker_receipt = optional_digest_text(parsed, "receipt_sha256")?;
        let marker_envelope = optional_digest_text(parsed, "envelope_sha256")?;
        let marker_payload = if version == TerminalMarkerVersion::Acd2 {
            optional_digest_text(parsed, "event_payload_sha256")?
        } else {
            None
        };

        if status == INCOMPLETE_TERMINAL_STATUS {
            // The INCOMPLETE marker has no evidence payload of any status. Only
            // the fields that exist in that marker version are inspected;
            // metadata and partial snapshot fields are not marker fields and
            // must not be queried here. A partial file left behind by a failed
            // directory publication is still not certified evidence.
            for (name, value) in [
                ("receipt_sha256", &marker_receipt),
                ("ledger_sha256", &marker_ledger),
                ("envelope_sha256", &marker_envelope),
            ] {
                if value.is_some() {
                    return Err(contract_violation_error(format!(
                        "an INCOMPLETE terminal commit cannot bind {name}"
                    )));
                }
            }
            if version == TerminalMarkerVersion::Acd2 && marker_payload.is_some() {
                return Err(contract_violation_error(
                    "an INCOMPLETE terminal commit cannot bind event_payload_sha256",
                ));
            }
            return Ok(());
        }

        if success {
            for (name, value) in [
                ("receipt_sha256", &marker_receipt),
                ("ledger_sha256", &marker_ledger),
                ("envelope_sha256", &marker_envelope),
            ] {
                if value.is_none() {
                    return Err(contract_violation_error(format!(
                        "a SUCCESS terminal commit must bind {name}"
                    )));
                }
            }
        }
        if version == TerminalMarkerVersion::Acd2 && marker_payload.is_none() {
            return Err(contract_violation_error(
                "an ACD2 terminal commit must bind event_payload_sha256",
            ));
        }

        let ledger = if success {
            read_bound_terminal_document(
                directory,
                root,
                parsed,
                "ledger_sha256",
                RUN_FILE_LEDGER,
                LEDGER_DOMAIN,
                DocumentFamily::SuccessLedger,
                &LEDGER_SET,
            )?
        } else {
            read_bound_terminal_document(
                directory,
                root,
                parsed,
                "ledger_sha256",
                RUN_FILE_LEDGER,
                LEDGER_DOMAIN,
                DocumentFamily::FailureLedger,
                &LEDGER_FAILURE_SET,
            )?
        };
        let receipt = if success {
            read_bound_terminal_document(
                directory,
                root,
                parsed,
                "receipt_sha256",
                RUN_FILE_RECEIPT,
                RECEIPT_DOMAIN,
                DocumentFamily::SuccessReceipt,
                &RECEIPT_SET,
            )?
        } else {
            read_bound_terminal_document(
                directory,
                root,
                parsed,
                "receipt_sha256",
                RUN_FILE_RECEIPT,
                RECEIPT_DOMAIN,
                DocumentFamily::FailureReceipt,
                &RECEIPT_FAILURE_SET,
            )?
        };
        let envelope = read_bound_terminal_document(
            directory,
            root,
            parsed,
            "envelope_sha256",
            RUN_FILE_ENVELOPE,
            ENVELOPE_DOMAIN,
            DocumentFamily::Envelope,
            &ENVELOPE_SET,
        )?;
        let payload = if version == TerminalMarkerVersion::Acd2 {
            read_bound_terminal_document(
                directory,
                root,
                parsed,
                "event_payload_sha256",
                RUN_FILE_EVENT_PAYLOAD,
                EVENT_PAYLOAD_DOMAIN,
                DocumentFamily::EventPayload,
                &EVENT_PAYLOAD_SET,
            )?
        } else {
            None
        };

        if let Some(document) = &ledger {
            require_terminal_document_identity(document, "terminal ledger", status, marker_token)?;
        }
        if let Some(document) = &receipt {
            require_terminal_document_identity(document, "terminal receipt", status, marker_token)?;
        }
        if let Some(document) = &payload {
            require_terminal_document_identity(document, "event payload", status, marker_token)?;
        }
        if let Some(document) = &payload {
            if let Some(expected_seed) = common_provenance(&receipt, &ledger, "source_seed")? {
                let payload_seed = optional_digest_text(document, "source_seed")?
                    .ok_or_else(|| {
                        contract_violation_error(
                            "an ACD2 event payload must carry a source_seed digest",
                        )
                    })?;
                if payload_seed != hex_digest(expected_seed) {
                    return Err(contract_violation_error(
                        "event payload source_seed does not match the terminal receipt/ledger source_seed",
                    ));
                }
            }
        }

        // Envelope -> receipt -> ledger.
        let envelope_receipt = match &envelope {
            Some(document) => optional_digest_text(document, "receipt_sha256")?,
            None => None,
        };
        require_reference_agreement(
            marker_receipt.as_deref(),
            envelope_receipt.as_deref(),
            "terminal commit",
            "envelope",
            "receipt_sha256",
        )?;

        let receipt_ledger = match &receipt {
            Some(document) => optional_digest_text(document, "ledger_sha256")?,
            None => None,
        };
        require_reference_agreement(
            marker_ledger.as_deref(),
            receipt_ledger.as_deref(),
            "terminal commit",
            "terminal receipt",
            "ledger_sha256",
        )?;

        // ACD2 payload -> receipt and ledger documents.
        if let Some(document) = &payload {
            let payload_receipt = optional_digest_text(document, "receipt_sha256")?;
            require_reference_agreement(
                marker_receipt.as_deref(),
                payload_receipt.as_deref(),
                "terminal commit",
                "event payload",
                "receipt_sha256",
            )?;
            let payload_ledger = optional_digest_text(document, "ledger_document_sha256")?;
            require_reference_agreement(
                marker_ledger.as_deref(),
                payload_ledger.as_deref(),
                "terminal commit",
                "event payload",
                "ledger_document_sha256",
            )?;
        }

        // Metadata is bound by both the receipt and the ledger when both exist.
        let receipt_metadata = match &receipt {
            Some(document) => optional_digest_text(document, "metadata_sha256")?,
            None => None,
        };
        let ledger_metadata = match &ledger {
            Some(document) => optional_digest_text(document, "metadata_sha256")?,
            None => None,
        };
        let metadata = match (&receipt, &ledger) {
            (Some(_), Some(_)) => {
                require_reference_agreement(
                    receipt_metadata.as_deref(),
                    ledger_metadata.as_deref(),
                    "terminal receipt",
                    "terminal ledger",
                    "metadata_sha256",
                )?;
                receipt_metadata.clone()
            }
            (Some(_), None) => receipt_metadata.clone(),
            (None, Some(_)) => ledger_metadata.clone(),
            (None, None) => None,
        };
        if success && metadata.is_none() {
            return Err(contract_violation_error(
                "a SUCCESS terminal commit must bind metadata_sha256",
            ));
        }
        if let Some(expected) = metadata {
            let Some(text) = read_document_text(directory, root, RUN_FILE_METADATA, "metadata")?
            else {
                return Err(contract_violation_error(format!(
                    "terminal commit binds metadata_sha256 but {RUN_FILE_METADATA} is missing from {}",
                    directory.path().display()
                )));
            };
            let metadata_document = verify_document(
                DocumentFamily::Metadata,
                &METADATA_SET,
                &text,
                RUN_FILE_METADATA,
            )?;
            let actual = hex_digest(selection_digest(METADATA_DOMAIN, text.as_bytes()));
            if actual != expected {
                return Err(contract_violation_error(
                    "terminal metadata_sha256 does not match the persisted metadata",
                ));
            }
            require_metadata_semantics(&metadata_document, marker_token)?;
            if let Some(receipt_document) = &receipt {
                require_metadata_matches(
                    &metadata_document,
                    receipt_document,
                    "terminal receipt",
                )?;
            }
            if let Some(ledger_document) = &ledger {
                require_metadata_matches(&metadata_document, ledger_document, "terminal ledger")?;
            }
        }

        // The partial snapshot digest is bound by the receipt and, for ACD2, by
        // the event payload. The ledger schema does not carry this field.
        let receipt_partial = match &receipt {
            Some(document) => optional_digest_text(document, "partial_snapshot_sha256")?,
            None => None,
        };
        let payload_partial = match &payload {
            Some(document) => optional_digest_text(document, "partial_snapshot_sha256")?,
            None => None,
        };
        if success && (receipt_partial.is_some() || payload_partial.is_some()) {
            return Err(contract_violation_error(
                "a SUCCESS terminal commit must not bind partial_snapshot_sha256",
            ));
        }
        let partial = match (&receipt, &payload) {
            (Some(_), Some(_)) => {
                require_reference_agreement(
                    receipt_partial.as_deref(),
                    payload_partial.as_deref(),
                    "terminal receipt",
                    "event payload",
                    "partial_snapshot_sha256",
                )?;
                receipt_partial.clone()
            }
            (Some(_), None) => receipt_partial.clone(),
            (None, Some(_)) => payload_partial.clone(),
            (None, None) => None,
        };
        if let Some(expected) = partial {
            let path = directory.path().join(RUN_FILE_PARTIAL);
            match std::fs::symlink_metadata(&path) {
                Ok(metadata) if metadata.file_type().is_symlink() => {
                    return Err(contract_violation_error(format!(
                        "partial snapshot {} is a symbolic link",
                        path.display()
                    )));
                }
                Ok(metadata) if !metadata.is_file() => {
                    return Err(contract_violation_error(format!(
                        "partial snapshot {} is not a regular file",
                        path.display()
                    )));
                }
                Ok(_) => {}
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                    return Err(contract_violation_error(format!(
                        "terminal commit binds partial_snapshot_sha256 but {RUN_FILE_PARTIAL} is missing from {}",
                        directory.path().display()
                    )));
                }
                Err(error) => {
                    return Err(evidence_io_error("inspect", &path, error));
                }
            }
            let bytes = directory.read_file(RUN_FILE_PARTIAL, root)?;
            let snapshot_source_seed =
                common_provenance(&receipt, &ledger, "source_seed")?.ok_or_else(|| {
                    contract_violation_error(
                        "a bound partial snapshot must carry a receipt or ledger source_seed",
                    )
                })?;
            let snapshot_input_sha256 =
                common_provenance(&receipt, &ledger, "search_input_sha256")?;
            let snapshot_config_sha256 = common_provenance(&receipt, &ledger, "config_sha256")?;
            let snapshot_stage = match &receipt {
                Some(document) => Some(top_level_text(&document.top_level, "failed_at_stage")?),
                None => None,
            };
            verify_partial_snapshot(
                &bytes,
                token,
                status,
                snapshot_source_seed,
                snapshot_input_sha256,
                snapshot_config_sha256,
                snapshot_stage,
            )?;
            let actual = hex_digest(sha256_bytes(&bytes));
            if actual != expected {
                return Err(contract_violation_error(
                    "terminal partial_snapshot_sha256 does not match the persisted partial snapshot",
                ));
            }
        }
        Ok(())
    }

    /// Read and fully verify the terminal marker. `Ok(None)` means no marker is
    /// present; a marker that fails schema, status, guard, token, or referenced
    /// document digest checks is a contract violation and never a success.
    fn read_terminal_commit(
        directory: &PinnedDirectory,
        root: &Path,
        expected_token: Option<[u8; 32]>,
    ) -> Result<Option<VerifiedTerminalCommit>, SearchError> {
        let path = directory.path().join(TERMINAL_COMMIT_FILE);
        match std::fs::symlink_metadata(&path) {
            Ok(metadata) if metadata.file_type().is_symlink() => {
                return Err(contract_violation_error(format!(
                    "selection terminal commit {} is a symbolic link",
                    path.display()
                )));
            }
            Ok(metadata) if !metadata.is_file() => {
                return Err(contract_violation_error(format!(
                    "selection terminal commit {} is not a regular file",
                    path.display()
                )));
            }
            Ok(_) => {}
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(evidence_io_error("inspect terminal commit", &path, error)),
        }
        let Some(text) = read_document_text(directory, root, TERMINAL_COMMIT_FILE, "terminal commit")?
        else {
            return Ok(None);
        };
        let (parsed, version) = terminal_marker_document(&text)?;
        let token_text = top_level_text(&parsed.top_level, "admission_token_sha256")?;
        let token = parse_hex_digest(token_text).ok_or_else(|| {
            contract_violation_error(
                "terminal commit admission_token_sha256 is not a 32-byte lowercase hex digest",
            )
        })?;
        if let Some(expected) = expected_token {
            if token != expected {
                return Err(contract_violation_error(format!(
                    "terminal commit token {} does not belong to run directory {}",
                    hex_digest(token),
                    hex_digest(expected)
                )));
            }
        }
        let status = top_level_text(&parsed.top_level, "terminal_status")?.to_owned();
        let evidence_complete = match parsed.top_level.get("evidence_complete") {
            Some(TopLevelValue::Bool(value)) => *value,
            Some(_) => {
                return Err(contract_violation_error(
                    "terminal commit evidence_complete is not a boolean",
                ));
            }
            None => {
                return Err(contract_violation_error(
                    "terminal commit is missing evidence_complete",
                ));
            }
        };
        let receipt_text = optional_digest_text(&parsed, "receipt_sha256")?;
        let ledger_text = optional_digest_text(&parsed, "ledger_sha256")?;
        let envelope_text = optional_digest_text(&parsed, "envelope_sha256")?;
        let payload_text = if version == TerminalMarkerVersion::Acd2 {
            optional_digest_text(&parsed, "event_payload_sha256")?
        } else {
            None
        };
        match status.as_str() {
            TERMINAL_STATUS_SUCCESS => {
                if !evidence_complete
                    || receipt_text.is_none()
                    || ledger_text.is_none()
                    || envelope_text.is_none()
                {
                    return Err(contract_violation_error(
                        "a SUCCESS terminal commit must be complete and must reference its receipt, ledger, and envelope digests",
                    ));
                }
                if version == TerminalMarkerVersion::Acd2 && payload_text.is_none() {
                    return Err(contract_violation_error(
                        "a 1.1 SUCCESS terminal commit must reference its external event payload digest",
                    ));
                }
            }
            INCOMPLETE_TERMINAL_STATUS => {
                if evidence_complete
                    || receipt_text.is_some()
                    || ledger_text.is_some()
                    || envelope_text.is_some()
                    || payload_text.is_some()
                {
                    return Err(contract_violation_error(
                        "an INCOMPLETE terminal commit must be incomplete and must reference no success document digest",
                    ));
                }
            }
            "FAILURE" | "CONTRACT_VIOLATION" | "ABORTED" => {}
            other => {
                return Err(contract_violation_error(format!(
                    "terminal commit status {other:?} is not a terminal status"
                )));
            }
        }
        verify_terminal_commit_references(directory, root, &parsed, version)?;
        let created_at = top_level_text(&parsed.top_level, "created_at")?.to_owned();
        Ok(Some(VerifiedTerminalCommit {
            sha256: selection_digest(version.domain(), text.as_bytes()),
            status,
            evidence_complete,
            token,
            receipt_sha256: receipt_text.as_deref().and_then(parse_hex_digest),
            ledger_sha256: ledger_text.as_deref().and_then(parse_hex_digest),
            envelope_sha256: envelope_text.as_deref().and_then(parse_hex_digest),
            event_payload_sha256: payload_text.as_deref().and_then(parse_hex_digest),
            created_at,
        }))
    }

    /// Parse a terminal marker in either accepted dialect.
    ///
    /// The 1.1 layout is read first. A 1.0 marker fails that pass because it
    /// lacks the required `event_payload_sha256` field, and is then accepted by
    /// the legacy field set, so old markers are read rather than rejected.
    fn terminal_marker_document(
        text: &str,
    ) -> Result<(ParsedDocument, TerminalMarkerVersion), SearchError> {
        let acd2_error = match verify_document(
            DocumentFamily::TerminalCommit,
            &TERMINAL_COMMIT_V2_SET,
            text,
            "terminal commit",
        ) {
            Ok(parsed) => {
                if marker_declares(&parsed, TerminalMarkerVersion::Acd2)? {
                    return Ok((parsed, TerminalMarkerVersion::Acd2));
                }
                contract_violation_error(
                    "a 1.1 terminal commit must declare the 1.1 schema and domain",
                )
            }
            Err(error) => error,
        };
        match verify_document(
            DocumentFamily::TerminalCommit,
            &TERMINAL_COMMIT_SET,
            text,
            "terminal commit",
        ) {
            Ok(parsed) => {
                if marker_declares(&parsed, TerminalMarkerVersion::Legacy)? {
                    Ok((parsed, TerminalMarkerVersion::Legacy))
                } else {
                    Err(contract_violation_error(
                        "a legacy terminal commit must declare the 1.0 schema and domain",
                    ))
                }
            }
            Err(legacy_error) => Err(contract_violation_error(format!(
                "terminal commit is neither a valid 1.1 marker ({}) nor a valid legacy 1.0 marker ({})",
                acd2_error.detail(),
                legacy_error.detail()
            ))),
        }
    }

    fn marker_declares(
        parsed: &ParsedDocument,
        version: TerminalMarkerVersion,
    ) -> Result<bool, SearchError> {
        let schema = top_level_text(&parsed.top_level, "schema")?;
        let domain = top_level_text(&parsed.top_level, "domain")?;
        Ok(schema == version.schema() && domain == version.domain())
    }

    /// Verify the whole stored DAG against the exact marker, then publish the
    /// marker in that order. Success and failure lanes share this boundary so a
    /// regression cannot verify first and write later on one path only.
    fn commit_terminal_marker(
        paths: &SelectionRunPaths,
        document: &CanonicalJson,
    ) -> Result<[u8; 32], SearchError> {
        verify_dag_before_commit(paths, document)?;
        write_terminal_commit(&paths.run_handle, &paths.root, paths.token, document)
    }

    /// Publish the terminal commit: synced temporary file, no-replace hard link,
    /// unlink the temporary, fsync the directory, then read the marker back and
    /// verify it end to end. Returns the marker digest.
    fn write_terminal_commit(
        directory: &PinnedDirectory,
        root: &Path,
        token: [u8; 32],
        document: &CanonicalJson,
    ) -> Result<[u8; 32], SearchError> {
        let text = canonical_text_or_error(document, "terminal commit")?;
        let parsed = verify_document(
            DocumentFamily::TerminalCommit,
            &TERMINAL_COMMIT_V2_SET,
            &text,
            "terminal commit",
        )?;
        if !marker_declares(&parsed, TerminalMarkerVersion::Acd2)? {
            return Err(contract_violation_error(
                "a written terminal commit must declare the 1.1 schema and domain",
            ));
        }
        let digest = selection_digest(TERMINAL_COMMIT_V2_DOMAIN, text.as_bytes());
        let temporary = format!("{TERMINAL_COMMIT_TEMPORARY_PREFIX}{}", unique_lock_suffix());
        directory
            .create_file(&temporary, root, text.as_bytes())
            .map_err(NewFileError::into_search_error)?;
        #[cfg(any(target_os = "linux", target_os = "android"))]
        {
            linkat(
                &directory.handle,
                temporary.as_str(),
                &directory.handle,
                TERMINAL_COMMIT_FILE,
                AtFlags::empty(),
            )
            .map_err(|error| match error {
                Errno::EXIST => invalid_configuration_error(format!(
                    "{SELECTION_EVIDENCE_CONFLICT}: terminal commit {} already exists; the no-replace hard link refused to overwrite it",
                    directory.path().join(TERMINAL_COMMIT_FILE).display()
                )),
                _ => evidence_errno_error(
                    "link terminal commit",
                    &directory.path().join(TERMINAL_COMMIT_FILE),
                    error,
                ),
            })?;
        }
        #[cfg(not(any(target_os = "linux", target_os = "android")))]
        {
            let target = directory.path().join(TERMINAL_COMMIT_FILE);
            if std::fs::symlink_metadata(&target).is_ok() {
                return Err(invalid_configuration_error(format!(
                    "{SELECTION_EVIDENCE_CONFLICT}: terminal commit {} already exists; it is never overwritten",
                    target.display()
                )));
            }
            std::fs::hard_link(directory.child_path(&temporary), &target)
                .map_err(|error| evidence_io_error("link terminal commit", &target, error))?;
        }
        directory.remove_file(&temporary, root)?;
        directory.sync()?;
        sync_parent_directory(&directory.path().join(TERMINAL_COMMIT_FILE))?;
        let verified = read_terminal_commit(directory, root, Some(token))?.ok_or_else(|| {
            contract_violation_error("terminal commit disappeared immediately after its hard link")
        })?;
        if verified.sha256 != digest {
            return Err(contract_violation_error(
                "terminal commit digest changed between its hard link and the verification read",
            ));
        }
        Ok(digest)
    }

    fn metadata_source_seed(directory: &PinnedDirectory, root: &Path) -> Option<[u8; 32]> {
        let text = read_document_text(directory, root, RUN_FILE_METADATA, "metadata")
            .ok()
            .flatten()?;
        let marker = "\"source_seed\":\"";
        let start = text.find(marker)? + marker.len();
        let rest = &text[start..];
        let end = rest.find('"')?;
        parse_hex_digest(&rest[..end])
    }

    impl SelectionEvidenceRoot {
        fn locks_directory(&self) -> Result<PinnedDirectory, SearchError> {
            self.runs_directory()?
                .child_directory_or_create(LOCK_DIRECTORY_NAME, &self.canonical)
        }

        /// Append every missing terminal event exactly once, keyed by
        /// `event_id = sha256(token || terminal_digest || status)`. The terminal
        /// commit stays authoritative: this only fills the external projection.
        pub fn reconcile_external_log(
            &self,
        ) -> Result<SelectionExternalLogReconcileReport, SearchError> {
            let mut report = SelectionExternalLogReconcileReport::default();
            let runs = self.runs_directory()?;
            let root = self.path().to_path_buf();
            let entries = std::fs::read_dir(runs.path())
                .map_err(|error| evidence_io_error("read runs directory", runs.path(), error))?;
            let mut directories: Vec<PathBuf> = Vec::new();
            for entry in entries {
                let entry = entry.map_err(|error| {
                    evidence_io_error("read runs directory entry", runs.path(), error)
                })?;
                let name = entry.file_name();
                let Some(name) = name.to_str() else {
                    continue;
                };
                if name == STAGING_DIRECTORY_NAME
                    || name == LOCK_DIRECTORY_NAME
                    || name.starts_with(RECLAIM_DIRECTORY_PREFIX)
                {
                    continue;
                }
                if parse_hex_digest(name).is_none() {
                    continue;
                }
                let path = entry.path();
                let metadata = path.symlink_metadata().map_err(|error| {
                    evidence_io_error("inspect run directory", &path, error)
                })?;
                if metadata.file_type().is_symlink() || !metadata.is_dir() {
                    continue;
                }
                directories.push(path);
            }
            directories.sort();
            for path in directories {
                let Some(token) = path
                    .file_name()
                    .and_then(|name| name.to_str())
                    .and_then(parse_hex_digest)
                else {
                    continue;
                };
                let directory = PinnedDirectory::open(&path, &root)?;
                let commit = match read_terminal_commit(&directory, &root, Some(token)) {
                    Ok(Some(commit)) => commit,
                    Ok(None) => continue,
                    Err(error) if error.is_io() => return Err(error),
                    Err(error) => {
                        return Err(commit_state_unknown_error(format!(
                            "{SELECTION_COMMIT_STATE_UNKNOWN}: external event log reconciliation cannot verify the terminal commit in {} ({}); the log is never rewritten",
                            path.display(),
                            error.detail()
                        )));
                    }
                };
                report.examined += 1;
                if !commit.evidence_complete {
                    continue;
                }
                let event_id = external_event_id(token, &hex_digest(commit.sha256), &commit.status);
                let status = match commit.status.as_str() {
                    TERMINAL_STATUS_SUCCESS => SelectionTerminalStatus::Success,
                    "FAILURE" => SelectionTerminalStatus::Failure,
                    "CONTRACT_VIOLATION" => SelectionTerminalStatus::ContractViolation,
                    "ABORTED" => SelectionTerminalStatus::Aborted,
                    _ => continue,
                };
                let event_name = if status == SelectionTerminalStatus::Success {
                    "SUCCESS_TERMINAL"
                } else {
                    "FAILURE_TERMINAL"
                };
                let source_seed = metadata_source_seed(&directory, &root).unwrap_or([0u8; 32]);
                // R35-08: a 1.1 marker's projection is rebuilt from the same
                // persisted event payload the first append used. Legacy 1.0
                // markers have no payload and are projected from the marker.
                let text = if commit.event_payload_sha256.is_some() {
                    let Ok(payload_text) = read_document_text(
                        &directory,
                        &root,
                        RUN_FILE_EVENT_PAYLOAD,
                        "event payload",
                    ) else {
                        report.deferred += 1;
                        continue;
                    };
                    let Some(payload_text) = payload_text else {
                        report.deferred += 1;
                        continue;
                    };
                    match external_event_line_from_payload(
                        &payload_text,
                        commit.sha256,
                        &event_id,
                    ) {
                        Ok(text) => text,
                        Err(_) => {
                            report.deferred += 1;
                            continue;
                        }
                    }
                } else {
                    let event = external_event_json(
                        event_name,
                        status,
                        token,
                        source_seed,
                        Some(path.as_path()),
                        None,
                        None,
                        None,
                        None,
                        commit.ledger_sha256,
                        commit.receipt_sha256,
                        None,
                        Some(commit.sha256),
                        &event_id,
                        &commit.created_at,
                    );
                    let Ok(text) = canonical_json_text(&event) else {
                        continue;
                    };
                    text
                };
                report.record(judge_external_append(self, &text, &event_id).judgement);
            }
            Ok(report)
        }
    }

    #[derive(Clone, Debug)]
    struct PartialSlot {
        slot_index: usize,
        key: CandidateKey,
        placement_mode: PlacementMode,
        coordinates: Vec<Vec3>,
        anchor_fit_rmsd_angstrom: f64,
        coarse_score: f64,
        detailed_score: f64,
        minimum_receptor_gap_angstrom: Option<f64>,
    }

    impl PartialSlot {
        fn from_candidate(candidate: &Candidate) -> Self {
            Self {
                slot_index: candidate.slot_index,
                key: candidate.key,
                placement_mode: candidate.placement_mode,
                coordinates: candidate.coordinates_angstrom.clone(),
                anchor_fit_rmsd_angstrom: candidate.anchor_fit_rmsd_angstrom,
                coarse_score: candidate.coarse_score,
                detailed_score: candidate.detailed_score,
                minimum_receptor_gap_angstrom: candidate.minimum_receptor_gap_angstrom,
            }
        }

        fn from_row(row: &SelectionRow) -> Self {
            Self {
                slot_index: row.slot_index,
                key: row.identity_key,
                placement_mode: row.placement_mode,
                coordinates: row.coordinates_angstrom.clone(),
                anchor_fit_rmsd_angstrom: row.anchor_fit_rmsd_angstrom,
                coarse_score: row.coarse_score,
                detailed_score: row.detailed_score,
                minimum_receptor_gap_angstrom: row.minimum_receptor_gap_angstrom,
            }
        }

        fn refresh(&mut self, candidate: &Candidate) {
            self.coarse_score = candidate.coarse_score;
            self.detailed_score = candidate.detailed_score;
            self.minimum_receptor_gap_angstrom = candidate.minimum_receptor_gap_angstrom;
        }
    }

    /// Selection-stage state captured before and at every failure point.
    ///
    /// Counters are initialised at API entry, so every post-token failure has a
    /// complete counter record (zeros when the failure happened before work).
    #[derive(Clone, Debug)]
    struct SelectionRunState {
        counters: SelectionCounters,
        /// Actual positive pair cap admitted by `SelectionCap::new`, or `None`
        /// when the run stopped before any cap was admitted. Never zero: an
        /// invalid zero cap is reject-not-admitted and stays `None`.
        pair_cap: Option<u64>,
        /// Actual reservations made by the admitted cap at the instant the
        /// failure stopped the run (not the observed selector total).
        pair_checks_reserved: u64,
        placement_completed: bool,
        coarse_completed: bool,
        detailed_completed: bool,
        counters_sealed: bool,
        slots: Vec<PartialSlot>,
        coarse_indices: Vec<usize>,
        refinement_indices: Vec<usize>,
        input_sha256: [u8; 32],
        config_sha256: [u8; 32],
        source_seed: [u8; 32],
    }

    impl SelectionRunState {
        fn new(input: &SearchInput, config: &SearchConfig) -> Self {
            Self {
                counters: SelectionCounters::default(),
                pair_cap: None,
                pair_checks_reserved: 0,
                placement_completed: false,
                coarse_completed: false,
                detailed_completed: false,
                counters_sealed: false,
                slots: Vec::new(),
                coarse_indices: Vec::new(),
                refinement_indices: Vec::new(),
                input_sha256: crate::identity::input_sha256(input),
                config_sha256: crate::identity::config_sha256(config),
                source_seed: input.source_seed,
            }
        }

        fn from_success(success: &SelectionSuccess) -> Self {
            Self {
                counters: success.counters,
                pair_cap: Some(success.pair_cap),
                pair_checks_reserved: success.pair_checks_reserved,
                placement_completed: true,
                coarse_completed: true,
                detailed_completed: true,
                counters_sealed: true,
                slots: success.rows.iter().map(PartialSlot::from_row).collect(),
                coarse_indices: success.coarse_indices.clone(),
                refinement_indices: success.refinement_indices.clone(),
                input_sha256: success.input_sha256,
                config_sha256: success.config_sha256,
                source_seed: success.source_seed,
            }
        }

        fn record_slots(&mut self, candidates: &[Candidate]) {
            self.slots = candidates.iter().map(PartialSlot::from_candidate).collect();
        }

        fn refresh_scores(&mut self, candidates: &[Candidate]) {
            for slot in &mut self.slots {
                if let Some(candidate) = candidates.get(slot.slot_index) {
                    slot.refresh(candidate);
                }
            }
        }
    }

    struct SelectionRunStop {
        terminal_status: SelectionTerminalStatus,
        stage: SelectionStage,
        error: SearchError,
        state: SelectionRunState,
    }

    fn terminal_status_for_error(error: &SearchError) -> SelectionTerminalStatus {
        match error.code() {
            SearchErrorCode::InternalInvariant => SelectionTerminalStatus::ContractViolation,
            _ => SelectionTerminalStatus::Failure,
        }
    }

    fn stop(
        stage: SelectionStage,
        error: SearchError,
        state: &SelectionRunState,
    ) -> SelectionRunStop {
        SelectionRunStop {
            terminal_status: terminal_status_for_error(&error),
            stage,
            error,
            state: state.clone(),
        }
    }

    fn contract_violation_error(detail: impl Into<String>) -> SearchError {
        SearchError::new(SearchErrorCode::InternalInvariant, detail)
    }

    fn invalid_configuration_error(detail: impl Into<String>) -> SearchError {
        SearchError::new(SearchErrorCode::InvalidConfiguration, detail)
    }

    /// Terminal evidence exists but cannot be verified, so the run's commit
    /// state is unknown. The caller must not overwrite the evidence and must not
    /// re-enter selection for the token; `COMMIT_STATE_UNKNOWN` is reported.
    fn commit_state_unknown_error(detail: impl Into<String>) -> SearchError {
        SearchError::new(SearchErrorCode::InternalInvariant, detail)
    }

    struct SelectionSuccess {
        rows: Vec<SelectionRow>,
        coarse_indices: Vec<usize>,
        refinement_indices: Vec<usize>,
        coarse_scores: Vec<f64>,
        detailed_scores: Vec<f64>,
        counters: SelectionCounters,
        pair_cap: u64,
        /// Actual reservations made by the admitted cap; equal to
        /// `counters.selector_pair_checks_total` after the cap check passes.
        pair_checks_reserved: u64,
        config_sha256: [u8; 32],
        input_sha256: [u8; 32],
        coordinates_sha256: [u8; 32],
        identity_keys_sha256: [u8; 32],
        slot_indices_sha256: [u8; 32],
        native_indices_sha256: [u8; 32],
        selection_scores_sha256: [u8; 32],
        signal_metadata_sha256: [u8; 32],
        source_seed: [u8; 32],
    }

    /// File names of one run directory.
    #[derive(Debug)]
    struct RunFiles {
        partial: PathBuf,
        metadata: PathBuf,
        ledger: PathBuf,
        receipt: PathBuf,
        envelope: PathBuf,
        failure_ledger: PathBuf,
    }

    impl RunFiles {
        fn under(directory: &Path) -> Self {
            Self {
                partial: directory.join(RUN_FILE_PARTIAL),
                metadata: directory.join(RUN_FILE_METADATA),
                ledger: directory.join(RUN_FILE_LEDGER),
                receipt: directory.join(RUN_FILE_RECEIPT),
                envelope: directory.join(RUN_FILE_ENVELOPE),
                failure_ledger: directory.join(RUN_FILE_FAILURE_LEDGER),
            }
        }
    }

    /// Paths and pinned handles of one run.
    ///
    /// `staging` is where every run file is written; `published` is the final
    /// run directory the documents refer to. Until `run_handle` has been
    /// renamed there is no run directory at all, so a crash can never leave a
    /// visible partial run. `is_published` becomes true exactly once the
    /// rename has been verified.
    #[derive(Debug)]
    struct SelectionRunPaths {
        token: [u8; 32],
        root: PathBuf,
        root_handle: Arc<File>,
        runs_handle: Arc<File>,
        staging_parent_handle: Arc<File>,
        run_handle: PinnedDirectory,
        staging_directory: PathBuf,
        directory: PathBuf,
        staging: RunFiles,
        published: RunFiles,
        external: PathBuf,
        /// Held for the lifetime of the run; dropped (and removed) on return.
        #[allow(dead_code)]
        _token_lock: Option<SelectionLock>,
    }

    impl SelectionRunPaths {
        fn is_published(&self) -> bool {
            self.run_handle.path() == self.directory.as_path()
        }

        fn evidence_root(&self) -> SelectionEvidenceRoot {
            SelectionEvidenceRoot {
                canonical: self.root.clone(),
                handle: self.root_handle.clone(),
            }
        }

        fn append_external(&self, bytes: &[u8]) -> Result<(), SearchError> {
            let root = PinnedDirectory::from_shared(&self.root, &self.root_handle)?;
            root.append_file(EXTERNAL_LOG_FILE, &self.root, bytes)?;
            Ok(())
        }
    }

    /// Name of the private staging directory of one run.
    ///
    /// The name starts with the admission token digest so a later attempt on
    /// the same token can find and mark any interrupted staging directory, and
    /// ends with a process-unique counter so concurrent runs cannot collide.
    fn staging_directory_name(admission_token_sha256: [u8; 32]) -> String {
        static STAGING_SEQUENCE: AtomicU64 = AtomicU64::new(1);
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|elapsed| elapsed.as_nanos())
            .unwrap_or(0);
        let sequence = STAGING_SEQUENCE.fetch_add(1, Ordering::Relaxed);
        format!(
            "{}-{}-{nanos}-{sequence}",
            hex_digest(admission_token_sha256),
            std::process::id()
        )
    }

    enum RunInitialisation {
        Ready(SelectionRunPaths),
        BlockedActiveOwner {
            pid: u32,
            process_start: String,
        },
        /// A verified terminal commit already exists for the token: no claim was
        /// written and no run was restarted. The original outcome is returned.
        AlreadyCommitted {
            terminal_status: SelectionTerminalStatus,
            terminal_sha256: [u8; 32],
        },
        RecoveredIncomplete,
        /// Terminal evidence exists but cannot be verified; the commit state is
        /// unknown and the token is never restarted.
        CommitStateUnknown { detail: String },
        /// The admission token was already consumed before any claim was
        /// written. The caller reports a rejection; no claim is left behind.
        AdmissionRejected(SearchError),
        /// No verified owner approval digest was supplied. No claim, memory
        /// consumption, staging directory, or evidence file was created.
        ApprovalRequired,
        /// An existing immutable claim was approved by another digest. The
        /// original claim and the original consumption are preserved; this
        /// call is not consumed and cannot enter selection.
        ClaimApprovalConflict,
        /// Incomplete evidence exists and no approved request is allowed to
        /// mutate it. The caller receives RECOVERY_REQUIRED; no marker, claim,
        /// journal, receipt, or external log is changed.
        RecoveryRequired,
    }

    /// A failure raised before `RunInitialisation::Ready` was produced.
    ///
    /// `consumed_token` records whether `SelectionAdmission::consume` actually
    /// succeeded on this call. `claim_published` records whether the durable
    /// claim existed before the failing operation. The two are deliberately
    /// independent: a claim can be durable while the in-memory admission is
    /// still unconsumed, and a lock-open failure can happen before either.
    struct InitialisationFailure {
        error: SearchError,
        consumed_token: bool,
        claim_published: bool,
    }

    impl From<SearchError> for InitialisationFailure {
        fn from(error: SearchError) -> Self {
            Self {
                error,
                consumed_token: false,
                claim_published: false,
            }
        }
    }

    fn initialise_run(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        admission: &SelectionAdmission,
        provenance: &SelectionProvenance,
    ) -> Result<RunInitialisation, InitialisationFailure> {
        let directory = evidence_root.run_directory(admission_token_sha256);
        // R35-02: ownership is a kernel flock on runs/locks/<token>.flock. The
        // descriptor is kept for the whole run; contention writes no claim.
        let locks = evidence_root.locks_directory()?;
        let runs = evidence_root.runs_directory()?;
        let run_id = unique_lock_suffix();
        let lock = match acquire_selection_lock(&locks, admission_token_sha256, &run_id)? {
            LockOutcome::ActiveOwner { pid, process_start } => {
                return Ok(RunInitialisation::BlockedActiveOwner { pid, process_start });
            }
            LockOutcome::Acquired { lock } => lock,
        };
        // R35-02: prior evidence is inspected read-only before anything is
        // written. A verified terminal commit returns ALREADY_COMMITTED with
        // the original outcome and writes no claim.
        match inspect_token_evidence(evidence_root, admission_token_sha256, &directory)? {
            TokenEvidenceRecovery::Committed {
                status,
                terminal_sha256,
            } => {
                let claim_name = claim_file_name(admission_token_sha256);
                let claim_path = locks.path().join(&claim_name);
                let bytes = match locks.read_file(&claim_name, evidence_root.path()) {
                    Ok(bytes) => Some(bytes),
                    Err(error) => match std::fs::symlink_metadata(&claim_path) {
                        Ok(_) => {
                            return Ok(RunInitialisation::CommitStateUnknown {
                                detail: format!(
                                    "{SELECTION_COMMIT_STATE_UNKNOWN}: committed token has a claim that exists but cannot be read ({error}); the claim is never overwritten and the token is not restarted"
                                ),
                            });
                        }
                        Err(metadata_error)
                            if metadata_error.kind() == std::io::ErrorKind::NotFound =>
                        {
                            None
                        }
                        Err(metadata_error) => {
                            return Ok(RunInitialisation::CommitStateUnknown {
                                detail: format!(
                                    "{SELECTION_COMMIT_STATE_UNKNOWN}: committed token claim metadata cannot be read ({metadata_error}); the claim is never overwritten and the token is not restarted"
                                ),
                            });
                        }
                    },
                };
                if let Some(bytes) = bytes {
                    let text = match std::str::from_utf8(&bytes) {
                        Ok(text) => text,
                        Err(_) => {
                            return Ok(RunInitialisation::CommitStateUnknown {
                                detail: format!(
                                    "{SELECTION_COMMIT_STATE_UNKNOWN}: committed token claim is not utf-8; the claim is never overwritten and the token is not restarted"
                                ),
                            });
                        }
                    };
                    match verify_existing_claim(
                        text,
                        admission_token_sha256,
                        admission.approval_sha256(),
                        transaction_contract_digest(),
                        evidence_root.path(),
                        &directory,
                    ) {
                        Ok(()) => {}
                        Err(ClaimVerificationError::ApprovalConflict) => {
                            return Ok(RunInitialisation::ClaimApprovalConflict);
                        }
                        Err(ClaimVerificationError::Other(error)) => {
                            return Ok(RunInitialisation::CommitStateUnknown {
                                detail: error.detail().to_owned(),
                            });
                        }
                        Err(ClaimVerificationError::Indeterminate(error)) => {
                            return Ok(RunInitialisation::CommitStateUnknown {
                                detail: error.detail().to_owned(),
                            });
                        }
                    }
                }
                return Ok(RunInitialisation::AlreadyCommitted {
                    terminal_status: status,
                    terminal_sha256,
                });
            }
            TokenEvidenceRecovery::Unknown { detail } => {
                return Ok(RunInitialisation::CommitStateUnknown { detail });
            }
            TokenEvidenceRecovery::Incomplete { .. } => {
                let Some(approval_sha256) = admission.approval_sha256() else {
                    return Ok(RunInitialisation::RecoveryRequired);
                };
                let claim_name = claim_file_name(admission_token_sha256);
                let bytes = match locks.read_file(&claim_name, evidence_root.path()) {
                    Ok(bytes) => bytes,
                    Err(_) => return Ok(RunInitialisation::RecoveryRequired),
                };
                let text = match std::str::from_utf8(&bytes) {
                    Ok(text) => text,
                    Err(_) => {
                        return Ok(RunInitialisation::CommitStateUnknown {
                            detail: format!(
                                "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted token claim is not utf-8; the claim is never overwritten and the token is not restarted"
                            ),
                        });
                    }
                };
                match verify_existing_claim(
                    text,
                    admission_token_sha256,
                    Some(approval_sha256),
                    transaction_contract_digest(),
                    evidence_root.path(),
                    &directory,
                ) {
                    Ok(()) => {}
                    Err(ClaimVerificationError::ApprovalConflict) => {
                        return Ok(RunInitialisation::ClaimApprovalConflict);
                    }
                    Err(ClaimVerificationError::Other(error)) => {
                        return Ok(RunInitialisation::CommitStateUnknown {
                            detail: error.detail().to_owned(),
                        });
                    }
                    Err(ClaimVerificationError::Indeterminate(error)) => {
                        return Ok(RunInitialisation::CommitStateUnknown {
                            detail: error.detail().to_owned(),
                        });
                    }
                }
                return match burn_incomplete_evidence(
                    evidence_root,
                    admission_token_sha256,
                    &directory,
                ) {
                    Ok(()) => Ok(RunInitialisation::RecoveredIncomplete),
                    Err(error) => Ok(RunInitialisation::CommitStateUnknown {
                        detail: error.detail().to_owned(),
                    }),
                };
            }
            TokenEvidenceRecovery::Absent => {}
        }
        // R35-03: a new claim requires the caller to supply the verified
        // owner approval record digest. Without it we stop before any claim,
        // memory consumption, or staging directory is created.
        let Some(approval_sha256) = admission.approval_sha256() else {
            return Ok(RunInitialisation::ApprovalRequired);
        };
        // R35-03: only a new run publishes the durable claim. The claim binds
        // the approval digest, the transaction contract digest, the token digest
        // and the evidence root, so it can never be replayed against another
        // build or evidence root. A failed claim write holds the run back.
        let claim_name = claim_file_name(admission_token_sha256);
        if let Ok(bytes) = locks.read_file(&claim_name, evidence_root.path()) {
            let text = match std::str::from_utf8(&bytes) {
                Ok(text) => text,
                Err(_) => {
                    return Ok(RunInitialisation::CommitStateUnknown {
                        detail: format!(
                            "{SELECTION_COMMIT_STATE_UNKNOWN}: persisted token claim is not utf-8; the claim is never overwritten and the token is not restarted"
                        ),
                    });
                }
            };
            match verify_existing_claim(
                text,
                admission_token_sha256,
                Some(approval_sha256),
                transaction_contract_digest(),
                evidence_root.path(),
                &directory,
            ) {
                Ok(()) => {}
                Err(ClaimVerificationError::ApprovalConflict) => {
                    return Ok(RunInitialisation::ClaimApprovalConflict);
                }
                Err(ClaimVerificationError::Other(error)) => {
                    return Ok(RunInitialisation::AdmissionRejected(error));
                }
                Err(ClaimVerificationError::Indeterminate(error)) => {
                    return Ok(RunInitialisation::CommitStateUnknown {
                        detail: error.detail().to_owned(),
                    });
                }
            }
        }
        let claim = match write_token_claim(
            &locks,
            admission_token_sha256,
            &run_id,
            evidence_root.path(),
            &directory,
            approval_sha256,
        ) {
            Ok(claim) => claim,
            Err(ClaimVerificationError::ApprovalConflict) => {
                return Ok(RunInitialisation::ClaimApprovalConflict);
            }
            Err(ClaimVerificationError::Other(error)) => {
                return Err(InitialisationFailure {
                    error,
                    consumed_token: false,
                    claim_published: false,
                });
            }
            Err(ClaimVerificationError::Indeterminate(error)) => {
                // The claim path may exist, but durability was not confirmed.
                // Keep the in-memory admission unconsumed; do not claim that the
                // path is absent or that a durable claim was published.
                return Err(InitialisationFailure {
                    error,
                    consumed_token: false,
                    claim_published: false,
                });
            }
        };
        if claim == ClaimOutcome::Existing {
            // A previous attempt claimed the token but produced no run
            // evidence: the token is burned and no second run is created.
            return Ok(RunInitialisation::RecoveredIncomplete);
        }
        // R35-04: consume the in-memory admission only after the durable claim
        // is published. If the claim write fails, the admission stays
        // unconsumed; if consume fails, the token is already durably burned and
        // no staging is created.
        if let Err(error) = admission.consume() {
            return Ok(RunInitialisation::AdmissionRejected(error));
        }
        let staging_parent = evidence_root
            .staging_parent_directory()
            .map_err(|error| InitialisationFailure {
                error,
                consumed_token: true,
                claim_published: true,
            })?;
        let mut run_handle: Option<PinnedDirectory> = None;
        for _ in 0..8 {
            match staging_parent
                .try_create_child_directory(
                    &staging_directory_name(admission_token_sha256),
                    evidence_root.path(),
                )
                .map_err(|error| InitialisationFailure {
                    error,
                    consumed_token: true,
                    claim_published: true,
                })?
            {
                Some(handle) => {
                    run_handle = Some(handle);
                    break;
                }
                None => continue,
            }
        }
        let Some(run_handle) = run_handle else {
            return Err(InitialisationFailure {
                error: evidence_io_error(
                    "create staging directory",
                    staging_parent.path(),
                    std::io::Error::new(
                        std::io::ErrorKind::AlreadyExists,
                        "staging directory names collided eight times",
                    ),
                ),
                consumed_token: true,
                claim_published: true,
            });
        };
        let staging_directory = run_handle.path().to_path_buf();
        Ok(RunInitialisation::Ready(SelectionRunPaths {
            token: admission_token_sha256,
            root: evidence_root.path().to_path_buf(),
            root_handle: Arc::clone(&evidence_root.handle),
            runs_handle: Arc::new(runs.handle),
            staging_parent_handle: Arc::new(staging_parent.handle),
            run_handle,
            staging: RunFiles::under(&staging_directory),
            published: RunFiles::under(&directory),
            staging_directory,
            directory,
            external: evidence_root.external_log_path(),
            _token_lock: Some(lock),
        }))
    }

    fn blocked_active_owner_failure(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        state: SelectionRunState,
        started_at: &str,
        pid: u32,
        process_start: &str,
    ) -> SelectionFailure {
        let finished_at = utc_now_rfc3339();
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error: SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                format!(
                    "{SELECTION_BLOCKED_ACTIVE_OWNER}: admission token {} is held by live owner pid {pid} (start {process_start}); no evidence file was written and the token was not consumed",
                    hex_digest(admission_token_sha256)
                ),
            ),
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(state.counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256,
            consumed_token: false,
            run_directory: None,
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: Some(SelectionLockOutcome::BlockedActiveOwner),
            failure_kind: SelectionFailureKind::Other,
            evidence_written: false,
            evidence_error: Some(
                "a live owner holds the admission token; no evidence file was written".to_owned(),
            ),
            started_at: started_at.to_owned(),
            finished_at,
        }
    }
    fn claim_approval_conflict_failure(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        state: SelectionRunState,
        started_at: &str,
    ) -> SelectionFailure {
        let finished_at = utc_now_rfc3339();
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error: contract_violation_error(format!(
                "token claim for {} was approved by another digest; the original claim and its consumption are preserved, this call is not consumed, and selection is not re-entered",
                hex_digest(admission_token_sha256)
            )),
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(state.counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256,
            consumed_token: false,
            run_directory: None,
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::ClaimApprovalConflict,
            evidence_written: false,
            evidence_error: Some(
                "an existing claim binds another approval digest; no evidence file was written".to_owned(),
            ),
            started_at: started_at.to_owned(),
            finished_at,
        }
    }

    fn recovery_required_failure(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        state: SelectionRunState,
        started_at: &str,
    ) -> SelectionFailure {
        let finished_at = utc_now_rfc3339();
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error: contract_violation_error(format!(
                "SELECTION_RECOVERY_REQUIRED: admission token {} has incomplete evidence and no verified approval; no marker, claim, journal, receipt, or external log was changed",
                hex_digest(admission_token_sha256)
            )),
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(state.counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256,
            consumed_token: false,
            run_directory: None,
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::RecoveryRequired,
            evidence_written: false,
            evidence_error: Some(
                "incomplete evidence exists and approval is required before any mutation; no evidence file was written".to_owned(),
            ),
            started_at: started_at.to_owned(),
            finished_at,
        }
    }

    fn approval_required_failure(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        state: SelectionRunState,
        started_at: &str,
    ) -> SelectionFailure {
        let finished_at = utc_now_rfc3339();
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error: SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                format!(
                    "SELECTION_APPROVAL_REQUIRED: admission token {} has no verified owner approval record digest; no claim, memory consumption, staging directory, or evidence file was written",
                    hex_digest(admission_token_sha256)
                ),
            ),
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(state.counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256,
            consumed_token: false,
            run_directory: None,
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::ApprovalRequired,
            evidence_written: false,
            evidence_error: Some(
                "no verified owner approval digest was supplied; no evidence file was written".to_owned(),
            ),
            started_at: started_at.to_owned(),
            finished_at,
        }
    }

    fn recovered_incomplete_failure(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        state: SelectionRunState,
        started_at: &str,
    ) -> SelectionFailure {
        let finished_at = utc_now_rfc3339();
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error: SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                format!(
                    "{SELECTION_RECOVERED_INCOMPLETE}: admission token {} was recovered from a stale lock and is burned; the token is never reused",
                    hex_digest(admission_token_sha256)
                ),
            ),
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(SelectionCounters::default()),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256,
            consumed_token: true,
            run_directory: None,
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: Some(SelectionLockOutcome::RecoveredIncomplete),
            failure_kind: SelectionFailureKind::Other,
            evidence_written: false,
            evidence_error: Some(
                "a stale admission-token lock was recovered; the token is burned and never reused"
                    .to_owned(),
            ),
            started_at: started_at.to_owned(),
            finished_at,
        }
    }

    fn already_committed_failure(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        state: SelectionRunState,
        started_at: &str,
        terminal_status: SelectionTerminalStatus,
        terminal_sha256: [u8; 32],
    ) -> SelectionFailure {
        let finished_at = utc_now_rfc3339();
        SelectionFailure {
            terminal_status,
            receipt_kind: SelectionReceiptKind::for_terminal(terminal_status),
            error: SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                format!(
                    "{SELECTION_ALREADY_COMMITTED}: admission token {} already holds a verified {} terminal commit {}; no claim was written and the historical evidence is never overwritten",
                    hex_digest(admission_token_sha256),
                    terminal_status.as_str(),
                    hex_digest(terminal_sha256)
                ),
            ),
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(state.counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256,
            consumed_token: true,
            run_directory: Some(evidence_root.run_directory(admission_token_sha256)),
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::Other,
            evidence_written: false,
            evidence_error: Some(
                "a verified terminal commit already exists; no claim was written and the run was not restarted"
                    .to_owned(),
            ),
            started_at: started_at.to_owned(),
            finished_at,
        }
    }

    fn commit_state_unknown_failure(
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        state: SelectionRunState,
        started_at: &str,
        detail: String,
    ) -> SelectionFailure {
        let finished_at = utc_now_rfc3339();
        let detail = if detail.starts_with(SELECTION_COMMIT_STATE_UNKNOWN) {
            detail
        } else {
            format!("{SELECTION_COMMIT_STATE_UNKNOWN}: {detail}")
        };
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error: SearchError::new(SearchErrorCode::InternalInvariant, detail),
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(state.counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256,
            consumed_token: true,
            run_directory: Some(evidence_root.run_directory(admission_token_sha256)),
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::Other,
            evidence_written: false,
            evidence_error: Some(
                "terminal evidence exists but cannot be verified; the commit state is unknown and the token is not restarted"
                    .to_owned(),
            ),
            started_at: started_at.to_owned(),
            finished_at,
        }
    }

    /// Run the A2 selection-only pipeline and persist FC02 terminal evidence.
    ///
    /// The token is consumed as the first observable action. Every later return
    /// is a [`SelectionFailure`]: failures write a failure receipt and a
    /// per-run canonical ledger, append one canonical line to the run failure
    /// ledger, and append a terminal event to the external failure event log.
    /// A run whose terminal evidence cannot be made durable never reports
    /// success.
    ///
    /// # Errors
    ///
    /// Returns a [`SelectionFailure`] for a reused token, a configuration or
    /// input rejection, a selection counter contract violation, an evidence
    /// initialisation failure, or a failure to persist success evidence.
    pub fn select_candidates(
        input: &SearchInput,
        config: &SearchConfig,
        pair_cap: Option<u64>,
        admission_token_sha256: [u8; 32],
        admission: &SelectionAdmission,
        evidence_root: &SelectionEvidenceRoot,
        provenance: &SelectionProvenance,
    ) -> Result<SelectionSnapshot, SelectionFailure> {
        let started_at = utc_now_rfc3339();
        let initial_state = SelectionRunState::new(input, config);
        let mut paths = match initialise_run(
            evidence_root,
            admission_token_sha256,
            admission,
            provenance,
        ) {
            Ok(RunInitialisation::Ready(paths)) => paths,
            Ok(RunInitialisation::AlreadyCommitted {
                terminal_status,
                terminal_sha256,
            }) => {
                return Err(already_committed_failure(
                    evidence_root,
                    admission_token_sha256,
                    initial_state,
                    &started_at,
                    terminal_status,
                    terminal_sha256,
                ));
            }
            Ok(RunInitialisation::CommitStateUnknown { detail }) => {
                return Err(commit_state_unknown_failure(
                    evidence_root,
                    admission_token_sha256,
                    initial_state,
                    &started_at,
                    detail,
                ));
            }
            Ok(RunInitialisation::BlockedActiveOwner { pid, process_start }) => {
                return Err(blocked_active_owner_failure(
                    evidence_root,
                    admission_token_sha256,
                    initial_state,
                    &started_at,
                    pid,
                    &process_start,
                ));
            }
            Ok(RunInitialisation::RecoveredIncomplete) => {
                return Err(recovered_incomplete_failure(
                    evidence_root,
                    admission_token_sha256,
                    initial_state,
                    &started_at,
                ));
            }
            Ok(RunInitialisation::AdmissionRejected(error)) => {
                return Err(record_admission_rejection(
                    error,
                    admission_token_sha256,
                    evidence_root,
                    &started_at,
                ));
            }
            Ok(RunInitialisation::ApprovalRequired) => {
                return Err(approval_required_failure(
                    evidence_root,
                    admission_token_sha256,
                    initial_state,
                    &started_at,
                ));
            }
            Ok(RunInitialisation::ClaimApprovalConflict) => {
                return Err(claim_approval_conflict_failure(
                    evidence_root,
                    admission_token_sha256,
                    initial_state,
                    &started_at,
                ));
            }
            Ok(RunInitialisation::RecoveryRequired) => {
                return Err(recovery_required_failure(
                    evidence_root,
                    admission_token_sha256,
                    initial_state,
                    &started_at,
                ));
            }
            Err(failure) => {
                let finished_at = utc_now_rfc3339();
                return Err(record_initialisation_failure(
                    failure.error,
                    evidence_root,
                    admission_token_sha256,
                    initial_state.input_sha256,
                    initial_state.config_sha256,
                    initial_state.source_seed,
                    failure.consumed_token,
                    failure.claim_published,
                    &started_at,
                    &finished_at,
                ));
            }
        };
        let started_entry = match started_event(
            &paths,
            admission_token_sha256,
            initial_state.input_sha256,
            initial_state.config_sha256,
            input.source_seed,
            provenance,
            &started_at,
        ) {
            Ok(entry) => entry,
            Err(error) => {
                let finished_at = utc_now_rfc3339();
                let stop = SelectionRunStop {
                    terminal_status: SelectionTerminalStatus::Aborted,
                    stage: SelectionStage::EvidenceInitialisation,
                    error,
                    state: initial_state,
                };
                return Err(failure_from_stop(
                    &mut paths,
                    stop,
                    provenance,
                    &started_at,
                    &finished_at,
                ));
            }
        };
        if let Err(error) = paths.append_external(format!("{started_entry}\n").as_bytes()) {
            let finished_at = utc_now_rfc3339();
            let stop = SelectionRunStop {
                terminal_status: SelectionTerminalStatus::Aborted,
                stage: SelectionStage::EvidenceInitialisation,
                error,
                state: initial_state,
            };
            return Err(failure_from_stop(
                &mut paths,
                stop,
                provenance,
                &started_at,
                &finished_at,
            ));
        }
        if let Err(error) = provenance.validate() {
            let finished_at = utc_now_rfc3339();
            let stop = SelectionRunStop {
                terminal_status: SelectionTerminalStatus::Failure,
                stage: SelectionStage::ConfigurationValidation,
                error,
                state: initial_state,
            };
            return Err(failure_from_stop(
                &mut paths,
                stop,
                provenance,
                &started_at,
                &finished_at,
            ));
        }
        match run_selection(
            input,
            config,
            pair_cap,
            admission_token_sha256,
            initial_state,
        ) {
            Ok(success) => finish_success(&mut paths, success, provenance, &started_at),
            Err(selection_stop) => {
                let finished_at = utc_now_rfc3339();
                Err(failure_from_stop(
                    &mut paths,
                    selection_stop,
                    provenance,
                    &started_at,
                    &finished_at,
                ))
            }
        }
    }

    fn run_selection(
        input: &SearchInput,
        config: &SearchConfig,
        pair_cap: Option<u64>,
        admission_token_sha256: [u8; 32],
        mut state: SelectionRunState,
    ) -> Result<SelectionSuccess, SelectionRunStop> {
        let cap_value = match pair_cap {
            Some(value) => value,
            None => {
                return Err(stop(
                    SelectionStage::PairCapAdmission,
                    invalid_configuration_error(
                        "selection pair cap is null; A2 defers the numeric cap to FC05/A3 and null means reject-not-admitted",
                    ),
                    &state,
                ));
            }
        };
        let mut cap = match SelectionCap::new(cap_value) {
            Ok(cap) => cap,
            Err(error) => return Err(stop(SelectionStage::PairCapAdmission, error, &state)),
        };
        // The cap is now admitted: every later failure must report this exact
        // positive value (never the requested value, never zero).
        state.pair_cap = Some(cap_value);
        if let Err(error) = reject_forbidden_selection_config(config) {
            return Err(stop(SelectionStage::ConfigurationValidation, error, &state));
        }
        if let Err(error) = validate_config(config) {
            return Err(stop(SelectionStage::ConfigurationValidation, error, &state));
        }
        if let Err(error) = validate_input(input, config) {
            return Err(stop(SelectionStage::InputValidation, error, &state));
        }
        if input.ligand_atoms.len() != SELECTION_PINNED_LIGAND_ATOMS {
            return Err(stop(
                SelectionStage::InputValidation,
                invalid_configuration_error(format!(
                    "selection-only A2 lane pins {SELECTION_PINNED_LIGAND_ATOMS} ligand atoms, observed {}",
                    input.ligand_atoms.len()
                )),
                &state,
            ));
        }
        if input.receptor_atoms.len() != SELECTION_PINNED_RECEPTOR_ATOMS {
            return Err(stop(
                SelectionStage::InputValidation,
                invalid_configuration_error(format!(
                    "selection-only A2 lane pins {SELECTION_PINNED_RECEPTOR_ATOMS} receptor atoms, observed {}",
                    input.receptor_atoms.len()
                )),
                &state,
            ));
        }

        let orientation_values = match orientations(input.source_seed, config.orientation_count) {
            Ok(values) => values,
            Err(error) => return Err(stop(SelectionStage::Preflight, error, &state)),
        };
        let combination_set = match compatible_combinations(input, config) {
            Ok(values) => values,
            Err(error) => return Err(stop(SelectionStage::Preflight, error, &state)),
        };
        let possible_candidate_slots = (combination_set.combinations.len() as u64)
            .checked_mul(config.generated_candidate_limit as u64);
        let Some(possible_candidate_slots) = possible_candidate_slots else {
            return Err(stop(
                SelectionStage::Preflight,
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "selection candidate slot product overflowed",
                ),
                &state,
            ));
        };
        let prospective_allocated_count =
            possible_candidate_slots.min(config.generated_candidate_limit as u64);
        if prospective_allocated_count != SELECTION_SLOT_COUNT as u64 {
            return Err(stop(
                SelectionStage::Preflight,
                invalid_configuration_error(format!(
                    "selection-only A2 lane requires exactly {SELECTION_SLOT_COUNT} prospective slots, observed {prospective_allocated_count}"
                )),
                &state,
            ));
        }
        if (config.coarse_keep as usize) < SELECTION_SLOT_COUNT
            || (config.refinement_keep as usize) < SELECTION_SLOT_COUNT
        {
            return Err(stop(
                SelectionStage::Preflight,
                invalid_configuration_error(format!(
                    "selection-only A2 lane requires coarse_keep and refinement_keep >= {SELECTION_SLOT_COUNT}"
                )),
                &state,
            ));
        }
        if let Err(error) =
            validate_composite_budget(input, config, prospective_allocated_count as usize)
        {
            return Err(stop(SelectionStage::Preflight, error, &state));
        }

        let mut counters = SelectionCounters::default();
        let (mut candidates, failures) = match place_candidates_instrumented(
            input,
            config,
            &orientation_values,
            &combination_set.combinations,
            combination_set.placement_mode,
            &mut counters,
        ) {
            Ok(value) => value,
            Err(error) => {
                state.counters = counters;
                return Err(stop(SelectionStage::Placement, error, &state));
            }
        };
        state.counters = counters;
        state.record_slots(&candidates);
        state.placement_completed = true;
        if !failures.is_empty() {
            return Err(stop(
                SelectionStage::Placement,
                contract_violation_error(format!(
                    "selection placement reported {} failures where zero are admissible",
                    failures.len()
                )),
                &state,
            ));
        }
        if counters.placement_attempts != SELECTION_SLOT_COUNT as u64
            || counters.placement_transforms != SELECTION_SLOT_COUNT as u64
            || counters.placement_successes != SELECTION_SLOT_COUNT as u64
            || counters.placement_failures != 0
        {
            return Err(stop(
                SelectionStage::Placement,
                contract_violation_error(format!(
                    "selection placement counters were {}/{}/{}/{} for attempts/transforms/successes/failures",
                    counters.placement_attempts,
                    counters.placement_transforms,
                    counters.placement_successes,
                    counters.placement_failures
                )),
                &state,
            ));
        }
        if candidates.len() != SELECTION_SLOT_COUNT {
            return Err(stop(
                SelectionStage::Placement,
                contract_violation_error(format!(
                    "selection placement returned {} candidates where {SELECTION_SLOT_COUNT} are required",
                    candidates.len()
                )),
                &state,
            ));
        }

        let coarse_indices = match coarse_select_instrumented(
            &mut candidates,
            input,
            config,
            &mut counters,
            &mut cap,
        ) {
            Ok(indices) => indices,
            Err(error) => {
                // P0-2: a rejected selector still reports the observed pair
                // checks; the total is never left at the legacy 0.
                let _ = counters.seal_selector_total();
                state.counters = counters;
                state.pair_checks_reserved = cap.reserved();
                return Err(stop(SelectionStage::CoarseSelection, error, &state));
            }
        };
        state.counters = counters;
        state.pair_checks_reserved = cap.reserved();
        state.coarse_indices = coarse_indices.clone();
        state.refresh_scores(&candidates);
        if coarse_indices.len() != SELECTION_SLOT_COUNT {
            return Err(stop(
                SelectionStage::CoarseSelection,
                contract_violation_error(format!(
                    "coarse selection returned {} indices where {SELECTION_SLOT_COUNT} are required",
                    coarse_indices.len()
                )),
                &state,
            ));
        }
        state.coarse_completed = true;

        let refinement_indices = match detailed_select_instrumented(
            &mut candidates,
            &coarse_indices,
            input,
            config,
            &mut counters,
            &mut cap,
        ) {
            Ok(indices) => indices,
            Err(error) => {
                // P0-2: a rejected selector still reports the observed pair
                // checks; the total is never left at the legacy 0.
                let _ = counters.seal_selector_total();
                state.counters = counters;
                state.pair_checks_reserved = cap.reserved();
                return Err(stop(SelectionStage::DetailedSelection, error, &state));
            }
        };
        state.counters = counters;
        state.pair_checks_reserved = cap.reserved();
        state.refinement_indices = refinement_indices.clone();
        state.refresh_scores(&candidates);
        if refinement_indices.len() != SELECTION_SLOT_COUNT {
            return Err(stop(
                SelectionStage::DetailedSelection,
                contract_violation_error(format!(
                    "detailed selection returned {} indices where {SELECTION_SLOT_COUNT} are required",
                    refinement_indices.len()
                )),
                &state,
            ));
        }
        state.detailed_completed = true;

        // Stop here. No evaluator and no refinement call may execute in the
        // selection-only lane.
        if let Err(error) = counters.seal_selector_total() {
            state.counters = counters;
            return Err(stop(SelectionStage::CounterValidation, error, &state));
        }
        state.counters = counters;
        state.counters_sealed = true;
        if let Err(error) = validate_selection_counters(&counters, input) {
            return Err(stop(SelectionStage::CounterValidation, error, &state));
        }
        if cap.reserved() != counters.selector_pair_checks_total {
            return Err(stop(
                SelectionStage::CapValidation,
                contract_violation_error(format!(
                    "selection cap reserved {} pair checks but the observed selector total is {}; the selector cap is reject-not-admitted",
                    cap.reserved(),
                    counters.selector_pair_checks_total
                )),
                &state,
            ));
        }

        // Test-only seam: after admission, counters and caps have succeeded, a
        // deliberately duplicated refinement index makes the final permutation
        // check fail inside SnapshotAssembly. Compiled only for crate unit tests.
        #[cfg(all(test, feature = "research-instrumentation"))]
        let refinement_indices = {
            let mut indices = refinement_indices;
            if take_duplicate_refinement_arm() {
                indices[1] = indices[0];
            }
            indices
        };

        let coarse_slots = match selection_slots(&candidates, &coarse_indices, "coarse") {
            Ok(value) => value,
            Err(error) => {
                return Err(stop(SelectionStage::SnapshotAssembly, error, &state));
            }
        };
        let refinement_slots = match selection_slots(&candidates, &refinement_indices, "refinement")
        {
            Ok(value) => value,
            Err(error) => {
                return Err(stop(SelectionStage::SnapshotAssembly, error, &state));
            }
        };
        state.coarse_indices = coarse_slots.clone();
        state.refinement_indices = refinement_slots.clone();
        let (rows, coarse_scores, detailed_scores) =
            match selection_rows_in_slot_order(&candidates, &coarse_indices) {
                Ok(value) => value,
                Err(error) => {
                    return Err(stop(SelectionStage::SnapshotAssembly, error, &state));
                }
            };
        if let Err(error) = require_complete_permutation(&refinement_slots, "refinement slots")
        {
            return Err(stop(SelectionStage::SnapshotAssembly, error, &state));
        }

        let config_sha256 = crate::identity::config_sha256(config);
        let input_sha256 = crate::identity::input_sha256(input);
        let coordinates_sha256 = selection_digest(
            COORDINATES_DOMAIN,
            &canonical_coordinates(&rows, &coarse_slots),
        );
        let identity_keys_sha256 = selection_digest(
            IDENTITY_DOMAIN,
            &canonical_identity_keys(&rows, &coarse_slots),
        );
        let slot_indices_sha256 = selection_digest(SLOT_INDICES_DOMAIN, &canonical_slot_indices());
        let native_indices_sha256 = selection_digest(
            INDICES_DOMAIN,
            &canonical_indices(&coarse_slots, &refinement_slots),
        );
        let selection_scores_sha256 = selection_digest(
            SCORES_DOMAIN,
            &canonical_scores(&coarse_scores, &detailed_scores),
        );
        let signal_metadata_sha256 = selection_digest(
            SIGNAL_METADATA_DOMAIN,
            &canonical_signal_metadata(&rows, &coarse_slots),
        );

        Ok(SelectionSuccess {
            rows,
            coarse_indices: coarse_slots,
            refinement_indices: refinement_slots,
            coarse_scores,
            detailed_scores,
            counters,
            // `run_selection` receives the requested `Option<u64>`; the success
            // records the admitted positive cap, never the option wrapper.
            pair_cap: cap_value,
            pair_checks_reserved: cap.reserved(),
            config_sha256,
            input_sha256,
            coordinates_sha256,
            identity_keys_sha256,
            slot_indices_sha256,
            native_indices_sha256,
            selection_scores_sha256,
            signal_metadata_sha256,
            source_seed: input.source_seed,
        })
    }
    struct PersistedSuccess {
        metadata: SelectionMetadata,
        ledger: SelectionLedger,
        receipt: SelectionReceipt,
        envelope: SelectionEnvelope,
        external_terminal_entry: Option<String>,
        external_log_status: SelectionExternalLogStatus,
        external_error: Option<SearchError>,
        created_at: String,
    }

    fn finish_success(
        paths: &mut SelectionRunPaths,
        success: SelectionSuccess,
        provenance: &SelectionProvenance,
        started_at: &str,
    ) -> Result<SelectionSnapshot, SelectionFailure> {
        match persist_success_evidence(paths, &success, provenance) {
            Ok(persisted) => {
                let evidence = SelectionEvidence {
                    schema_id: SELECTION_EVIDENCE_SCHEMA_ID,
                    run_directory: paths.directory.clone(),
                    partial_snapshot_path: None,
                    partial_snapshot_sha256: None,
                    metadata_path: paths.published.metadata.clone(),
                    metadata_sha256: persisted.metadata.sha256,
                    ledger_path: paths.published.ledger.clone(),
                    ledger_payload_sha256: persisted.ledger.sha256,
                    ledger_document_sha256: persisted.ledger.sha256,
                    receipt_path: paths.published.receipt.clone(),
                    receipt_sha256: persisted.receipt.sha256,
                    envelope_path: paths.published.envelope.clone(),
                    envelope_sha256: persisted.envelope.sha256,
                    failure_ledger_path: paths.published.failure_ledger.clone(),
                    external_log_path: paths.external.clone(),
                    external_terminal_entry: persisted.external_terminal_entry,
                    external_log_status: persisted.external_log_status,
                    created_at: persisted.created_at,
                };
                Ok(SelectionSnapshot {
                    rows: success.rows,
                    coarse_indices: success.coarse_indices,
                    refinement_indices: success.refinement_indices,
                    coarse_scores: success.coarse_scores,
                    detailed_scores: success.detailed_scores,
                    counters: success.counters,
                    pair_cap: success.pair_cap,
                    metadata: persisted.metadata,
                    ledger: persisted.ledger,
                    receipt: persisted.receipt,
                    envelope: persisted.envelope,
                    config_sha256: success.config_sha256,
                    input_sha256: success.input_sha256,
                    selection_only: true,
                    external_log_status: persisted.external_log_status,
                    evidence,
                })
            }
            Err(error) => {
                let finished_at = utc_now_rfc3339();
                Err(success_aborted_failure(
                    paths,
                    &success,
                    error,
                    provenance,
                    started_at,
                    &finished_at,
                ))
            }
        }
    }

    fn persist_success_evidence(
        paths: &mut SelectionRunPaths,
        success: &SelectionSuccess,
        provenance: &SelectionProvenance,
    ) -> Result<PersistedSuccess, SearchError> {
        let created_at = utc_now_rfc3339();
        // S -> M first, then S -> L, then L -> R, then R -> E. Every document
        // is written into the private staging directory, so a crash before the
        // publish leaves no run directory behind.
        let metadata = metadata_document(paths.token, provenance, success)?;
        let (_, metadata_identity) = paths.run_handle.create_file_verified(
            RUN_FILE_METADATA,
            &paths.root,
            metadata.json.as_bytes(),
        )?;
        let ledger = success_ledger_document(paths.token, provenance, success, &metadata, &created_at)?;
        let (_, ledger_identity) = paths.run_handle.create_file_verified(
            RUN_FILE_LEDGER,
            &paths.root,
            ledger.json.as_bytes(),
        )?;
        let receipt = success_receipt_document(paths.token, provenance, success, &metadata, &ledger, &created_at)?;
        let (_, receipt_identity) = paths.run_handle.create_file_verified(
            RUN_FILE_RECEIPT,
            &paths.root,
            receipt.json.as_bytes(),
        )?;
        let envelope = envelope_document(&receipt)?;
        let (_, envelope_identity) = paths.run_handle.create_file_verified(
            RUN_FILE_ENVELOPE,
            &paths.root,
            envelope.json.as_bytes(),
        )?;
        // P0-E: the external event payload is written before the marker and
        // before the publish. It cannot reference the marker digest or the
        // event id, both of which are derived from the marker afterwards.
        let event_payload = event_payload_document(
            "SUCCESS_TERMINAL",
            SelectionTerminalStatus::Success,
            paths.token,
            success.source_seed,
            Some(paths.directory.as_path()),
            None,
            None,
            None,
            Some(ledger.sha256),
            Some(ledger.sha256),
            Some(receipt.sha256),
            None,
            &created_at,
        );
        let (event_payload_json, event_payload_sha256, event_payload_identity) =
            write_event_payload(paths, &event_payload)?;
        // R35-08: the persisted payload is read back and re-hashed before the
        // marker binds it, so a mismatch fails closed before the commit point.
        let payload_text =
            read_verified_event_payload(paths, event_payload_sha256, &event_payload_json)?;

        // Materialise the run directory: one atomic no-replace rename of a
        // fully synced directory, verified against the descriptor that was
        // written.
        paths.run_handle.publish_verified(
            &paths.staging_parent_handle,
            &paths.runs_handle,
            &paths.directory,
            &paths.root,
            &[
                (RUN_FILE_METADATA, metadata_identity),
                (RUN_FILE_LEDGER, ledger_identity),
                (RUN_FILE_RECEIPT, receipt_identity),
                (RUN_FILE_ENVELOPE, envelope_identity),
                (RUN_FILE_EVENT_PAYLOAD, event_payload_identity),
            ],
        )?;
        // P0-B: the terminal commit is the single durable commit point and is
        // written immediately after the publish, before any external event.
        let commit = terminal_commit_document(
            paths.token,
            SelectionTerminalStatus::Success.as_str(),
            true,
            Some(receipt.sha256),
            Some(ledger.sha256),
            Some(envelope.sha256),
            Some(event_payload_sha256),
            &created_at,
        );
        // R35-07: the whole stored DAG is verified against the exact marker
        // before the marker is published; both lanes share one boundary.
        let terminal_commit_sha256 = commit_terminal_marker(paths, &commit)?;
        // P0-D: the external log is a projection of the authoritative terminal
        // commit. The event id binds token, marker digest, and status, so a
        // recovery append can never double count and never flips the result.
        let event_id = external_event_id(
            paths.token,
            &hex_digest(terminal_commit_sha256),
            SelectionTerminalStatus::Success.as_str(),
        );
        // R35-08: the projection is rebuilt from the same persisted payload the
        // marker bound, so the first append and every reconcile append agree.
        let mut external_terminal_entry: Option<String> = None;
        let mut external_log_status = SelectionExternalLogStatus::Deferred;
        let mut external_error = None;
        match external_event_line_from_payload(&payload_text, terminal_commit_sha256, &event_id) {
            Ok(entry) => {
                let (status, error) =
                    append_external_event_once(&paths.evidence_root(), &entry, &event_id);
                external_terminal_entry = Some(entry);
                external_log_status = status;
                external_error = error;
            }
            Err(error) => external_error = Some(error),
        }
        if let Some(error) = external_error.as_ref() {
            // A deferred projection never changes the committed terminal
            // result; the recovery sweep appends the same event id once.
            eprintln!(
                "betelgeuze-docking-search: external event log append deferred for token {}: {}",
                hex_digest(paths.token),
                error.detail()
            );
        }
        Ok(PersistedSuccess {
            metadata,
            ledger,
            receipt,
            envelope,
            external_terminal_entry,
            external_log_status,
            external_error,
            created_at,
        })
    }

    fn metadata_document(
        token: [u8; 32],
        provenance: &SelectionProvenance,
        success: &SelectionSuccess,
    ) -> Result<SelectionMetadata, SearchError> {
        let value = json_object(vec![
            ("schema", json_text(METADATA_SCHEMA)),
            ("domain", json_text(METADATA_DOMAIN)),
            ("coordinates_sha256", json_hex(success.coordinates_sha256)),
            ("slot_indices_sha256", json_hex(success.slot_indices_sha256)),
            ("native_indices_sha256", json_hex(success.native_indices_sha256)),
            (
                "selection_scores_sha256",
                json_hex(success.selection_scores_sha256),
            ),
            ("identity_keys_sha256", json_hex(success.identity_keys_sha256)),
            ("signal_metadata_sha256", json_hex(success.signal_metadata_sha256)),
            ("admission_token_sha256", json_hex(token)),
            ("binary_sha256", json_hex(provenance.binary_sha256)),
            ("source_closure_sha256", json_hex(provenance.source_closure_sha256)),
            (
                "feature_manifest_sha256",
                json_hex(provenance.feature_manifest_sha256),
            ),
            ("search_input_sha256", json_hex(success.input_sha256)),
            ("source_seed", json_hex(success.source_seed)),
            ("config_sha256", json_hex(success.config_sha256)),
            (
                "encoder_manifest_sha256",
                json_hex(provenance.encoder_manifest_sha256),
            ),
        ]);
        let json = canonical_text_or_error(&value, "metadata")?;
        verify_document(DocumentFamily::Metadata, &METADATA_SET, &json, "metadata")?;
        Ok(SelectionMetadata {
            sha256: selection_digest(METADATA_DOMAIN, json.as_bytes()),
            json,
        })
    }

    fn success_ledger_document(
        token: [u8; 32],
        provenance: &SelectionProvenance,
        success: &SelectionSuccess,
        metadata: &SelectionMetadata,
        created_at: &str,
    ) -> Result<SelectionLedger, SearchError> {
        let value = json_object(vec![
            ("schema", json_text(LEDGER_SCHEMA)),
            ("domain", json_text(LEDGER_DOMAIN)),
            ("coordinates_sha256", json_hex(success.coordinates_sha256)),
            ("metadata_sha256", json_hex(metadata.sha256)),
            ("admission_token_sha256", json_hex(token)),
            ("binary_sha256", json_hex(provenance.binary_sha256)),
            ("source_closure_sha256", json_hex(provenance.source_closure_sha256)),
            (
                "feature_manifest_sha256",
                json_hex(provenance.feature_manifest_sha256),
            ),
            ("search_input_sha256", json_hex(success.input_sha256)),
            ("source_seed", json_hex(success.source_seed)),
            ("config_sha256", json_hex(success.config_sha256)),
            (
                "encoder_manifest_sha256",
                json_hex(provenance.encoder_manifest_sha256),
            ),
            (
                "actual_counters",
                counters_object(
                    &success.counters,
                    Some(success.pair_cap),
                    success.pair_checks_reserved,
                ),
            ),
            ("terminal_status", json_text(TERMINAL_STATUS_SUCCESS)),
            ("failure_reason", json_null()),
            ("created_at", json_text(created_at)),
        ]);
        let json = canonical_text_or_error(&value, "run ledger")?;
        verify_document(DocumentFamily::SuccessLedger, &LEDGER_SET, &json, "run ledger")?;
        Ok(SelectionLedger {
            sha256: selection_digest(LEDGER_DOMAIN, json.as_bytes()),
            json,
        })
    }

    fn success_receipt_document(
        token: [u8; 32],
        provenance: &SelectionProvenance,
        success: &SelectionSuccess,
        metadata: &SelectionMetadata,
        ledger: &SelectionLedger,
        created_at: &str,
    ) -> Result<SelectionReceipt, SearchError> {
        let value = json_object(vec![
            (
                "receipt_schema_version",
                json_text(SELECTION_RECEIPT_SCHEMA_VERSION),
            ),
            ("receipt_kind", json_text(RECEIPT_KIND_SUCCESS)),
            ("terminal_status", json_text(TERMINAL_STATUS_SUCCESS)),
            ("failure_reason", json_null()),
            ("admission_token_sha256", json_hex(token)),
            ("binary_sha256", json_hex(provenance.binary_sha256)),
            ("source_closure_sha256", json_hex(provenance.source_closure_sha256)),
            (
                "feature_manifest_sha256",
                json_hex(provenance.feature_manifest_sha256),
            ),
            ("search_input_sha256", json_hex(success.input_sha256)),
            ("source_seed", json_hex(success.source_seed)),
            ("config_sha256", json_hex(success.config_sha256)),
            (
                "encoder_manifest_sha256",
                json_hex(provenance.encoder_manifest_sha256),
            ),
            ("coordinates_sha256", json_hex(success.coordinates_sha256)),
            ("metadata_sha256", json_hex(metadata.sha256)),
            ("ledger_sha256", json_hex(ledger.sha256)),
            (
                "actual_counters",
                counters_object(
                    &success.counters,
                    Some(success.pair_cap),
                    success.pair_checks_reserved,
                ),
            ),
            ("created_at", json_text(created_at)),
            ("success", json_bool(true)),
            ("partial_snapshot_sha256", json_null()),
            ("all_guards_passed", json_bool(true)),
            ("native_indices_complete", json_bool(true)),
            ("scores_complete", json_bool(true)),
        ]);
        let json = canonical_text_or_error(&value, "run receipt")?;
        verify_document(DocumentFamily::SuccessReceipt, &RECEIPT_SET, &json, "run receipt")?;
        let receipt = SelectionReceipt {
            sha256: selection_digest(RECEIPT_DOMAIN, json.as_bytes()),
            json,
            receipt_schema_version: SELECTION_RECEIPT_SCHEMA_VERSION,
            receipt_kind: RECEIPT_KIND_SUCCESS,
            terminal_status: TERMINAL_STATUS_SUCCESS.to_owned(),
            admission_token_sha256: token,
            binary_sha256: provenance.binary_sha256,
            source_closure_sha256: G0_SOURCE_CLOSURE_SHA256,
            feature_manifest_sha256: provenance.feature_manifest_sha256,
            search_input_sha256: Some(success.input_sha256),
            source_seed_hex: hex_digest(success.source_seed),
            config_sha256: Some(success.config_sha256),
            encoder_manifest_sha256: Some(provenance.encoder_manifest_sha256),
            coordinates_sha256: Some(success.coordinates_sha256),
            metadata_sha256: Some(metadata.sha256),
            ledger_sha256: Some(ledger.sha256),
            pair_cap: success.pair_cap,
            created_at: created_at.to_owned(),
        };
        if !receipt.has_valid_sha256() {
            return Err(contract_violation_error(
                "selection success receipt digest did not validate",
            ));
        }
        Ok(receipt)
    }

    fn envelope_document(receipt: &SelectionReceipt) -> Result<SelectionEnvelope, SearchError> {
        let value = json_object(vec![
            ("schema", json_text(ENVELOPE_SCHEMA)),
            ("domain", json_text(ENVELOPE_DOMAIN)),
            ("receipt_sha256", json_hex(receipt.sha256)),
        ]);
        let json = canonical_text_or_error(&value, "envelope")?;
        verify_document(DocumentFamily::Envelope, &ENVELOPE_SET, &json, "envelope")?;
        Ok(SelectionEnvelope {
            sha256: selection_digest(ENVELOPE_DOMAIN, json.as_bytes()),
            json,
        })
    }

    fn counters_object(
        counters: &SelectionCounters,
        pair_cap: Option<u64>,
        pair_checks_reserved: u64,
    ) -> CanonicalJson {
        debug_assert!(
            pair_cap != Some(0),
            "an admitted pair cap is positive; unknown caps are null, never zero"
        );
        json_object(vec![
            ("coarse_candidates_scored", json_int(counters.coarse_candidates_scored)),
            ("coarse_ligand_atom_ops", json_int(counters.coarse_ligand_atom_ops)),
            (
                "coarse_receptor_overlap_checks",
                json_int(counters.coarse_receptor_overlap_checks),
            ),
            ("detailed_candidates_scored", json_int(counters.detailed_candidates_scored)),
            ("detailed_atom_pair_checks", json_int(counters.detailed_atom_pair_checks)),
            ("pair_cap", pair_cap.map_or_else(json_null, json_int)),
            ("placement_pair_checks", json_int(counters.placement_pair_checks)),
            ("placement_attempts", json_int(counters.placement_attempts)),
            ("placement_transforms", json_int(counters.placement_transforms)),
            ("placement_successes", json_int(counters.placement_successes)),
            ("placement_failures", json_int(counters.placement_failures)),
            ("selector_pair_checks_reserved", json_int(pair_checks_reserved)),
            ("selector_pair_checks_total", json_int(counters.selector_pair_checks_total)),
        ])
    }

    enum DocumentFamily {
        Metadata,
        SuccessLedger,
        FailureLedger,
        SuccessReceipt,
        FailureReceipt,
        Envelope,
        /// Durability-lane terminal commit marker. It carries no success or
        /// failure status contract of its own; `evidence_complete` is checked
        /// by the recovery/publish paths.
        TerminalCommit,
        /// Immutable external event payload written before the terminal
        /// commit. It has no terminal status semantics of its own.
        EventPayload,
    }

    /// Scalar values captured from the top level of a canonical document.
    #[derive(Clone, Debug, PartialEq, Eq)]
    enum TopLevelValue {
        Text(String),
        Bool(bool),
        Null,
    }

    /// Terminal facts the validator must expose to status semantics: every
    /// top-level scalar plus the nullable nested counter `pair_cap`.
    #[derive(Debug, Default)]
    struct ParsedDocument {
        top_level: BTreeMap<String, TopLevelValue>,
        counter_pair_cap: Option<Option<u64>>,
    }

    fn verify_document(
        family: DocumentFamily,
        set: &FieldSet,
        json: &str,
        label: &str,
    ) -> Result<ParsedDocument, SearchError> {
        let parsed = CanonicalValidator::new(json.as_bytes())
            .validate(set)
            .map_err(|error| {
                contract_violation_error(format!(
                    "{label} canonical json failed validation: {}",
                    error.detail()
                ))
            })?;
        verify_terminal_semantics(family, &parsed).map_err(|error| {
            contract_violation_error(format!(
                "{label} terminal semantics failed validation: {}",
                error.detail()
            ))
        })?;
        Ok(parsed)
    }

    /// Enforces the status-specific field contract on a structurally valid
    /// canonical document. Success documents must carry a null failure reason
    /// and no failure lane fields; failure documents must carry a terminal
    /// failure status, the matching receipt kind, a non-empty failure reason and
    /// a non-empty stage/error triple, and must not carry success-shaped fields.
    fn verify_terminal_semantics(
        family: DocumentFamily,
        parsed: &ParsedDocument,
    ) -> Result<(), SearchError> {
        let fields = &parsed.top_level;
        if parsed.counter_pair_cap == Some(Some(0)) {
            return Err(contract_violation_error(
                "actual_counters.pair_cap is zero; an unknown cap is null and an admitted cap is positive",
            ));
        }
        match family {
            DocumentFamily::Metadata
            | DocumentFamily::Envelope
            | DocumentFamily::TerminalCommit
            | DocumentFamily::EventPayload => Ok(()),
            DocumentFamily::SuccessLedger => {
                require_text_value(fields, "terminal_status", TERMINAL_STATUS_SUCCESS)?;
                require_null_value(fields, "failure_reason")?;
                reject_field(fields, "failed_at_stage")?;
                reject_field(fields, "error_code")?;
                reject_field(fields, "error_message")?;
                Ok(())
            }
            DocumentFamily::FailureLedger => {
                failure_status(fields, "terminal_status")?;
                require_non_empty_text_value(fields, "failure_reason")?;
                reject_field(fields, "success")?;
                Ok(())
            }
            DocumentFamily::SuccessReceipt => {
                require_text_value(fields, "terminal_status", TERMINAL_STATUS_SUCCESS)?;
                require_text_value(fields, "receipt_kind", RECEIPT_KIND_SUCCESS)?;
                require_null_value(fields, "failure_reason")?;
                require_bool_value(fields, "success", true)?;
                reject_field(fields, "failed_at_stage")?;
                reject_field(fields, "error_code")?;
                reject_field(fields, "error_message")?;
                Ok(())
            }
            DocumentFamily::FailureReceipt => {
                let status = failure_status(fields, "terminal_status")?;
                let expected_kind = match status {
                    "FAILURE" => "FAILURE_RECEIPT",
                    "CONTRACT_VIOLATION" => "CONTRACT_VIOLATION_RECEIPT",
                    "ABORTED" => "ABORTED_RECEIPT",
                    _ => unreachable!("failure_status only admits failure statuses"),
                };
                require_text_value(fields, "receipt_kind", expected_kind)?;
                require_non_empty_text_value(fields, "failure_reason")?;
                for field in ["failed_at_stage", "error_code", "error_message"] {
                    require_non_empty_text_value(fields, field)?;
                }
                for field in [
                    "success",
                    "all_guards_passed",
                    "native_indices_complete",
                    "scores_complete",
                ] {
                    reject_field(fields, field)?;
                }
                Ok(())
            }
        }
    }

    fn top_level_text<'a>(
        fields: &'a BTreeMap<String, TopLevelValue>,
        name: &str,
    ) -> Result<&'a str, SearchError> {
        match fields.get(name) {
            Some(TopLevelValue::Text(value)) => Ok(value),
            Some(_) => Err(contract_violation_error(format!(
                "canonical field {name} must be text"
            ))),
            None => Err(contract_violation_error(format!(
                "canonical field {name} is missing from the captured terminal fields"
            ))),
        }
    }

    fn require_text_value(
        fields: &BTreeMap<String, TopLevelValue>,
        name: &str,
        expected: &str,
    ) -> Result<(), SearchError> {
        let actual = top_level_text(fields, name)?;
        if actual != expected {
            return Err(contract_violation_error(format!(
                "canonical field {name} is {actual:?} where {expected:?} is required"
            )));
        }
        Ok(())
    }

    fn failure_status<'a>(
        fields: &'a BTreeMap<String, TopLevelValue>,
        name: &str,
    ) -> Result<&'a str, SearchError> {
        let status = top_level_text(fields, name)?;
        match status {
            "FAILURE" | "CONTRACT_VIOLATION" | "ABORTED" => Ok(status),
            "SUCCESS" => Err(contract_violation_error(
                "failure-lane terminal_status must not be SUCCESS",
            )),
            _ => Err(contract_violation_error(format!(
                "failure-lane terminal_status {status:?} is not a terminal failure status"
            ))),
        }
    }

    fn require_null_value(
        fields: &BTreeMap<String, TopLevelValue>,
        name: &str,
    ) -> Result<(), SearchError> {
        match fields.get(name) {
            Some(TopLevelValue::Null) => Ok(()),
            Some(_) => Err(contract_violation_error(format!(
                "canonical field {name} must be null"
            ))),
            None => Err(contract_violation_error(format!(
                "canonical field {name} is missing from the captured terminal fields"
            ))),
        }
    }

    fn require_bool_value(
        fields: &BTreeMap<String, TopLevelValue>,
        name: &str,
        expected: bool,
    ) -> Result<(), SearchError> {
        match fields.get(name) {
            Some(TopLevelValue::Bool(value)) if *value == expected => Ok(()),
            Some(TopLevelValue::Bool(value)) => Err(contract_violation_error(format!(
                "canonical field {name} is {value} where {expected} is required"
            ))),
            Some(_) => Err(contract_violation_error(format!(
                "canonical field {name} must be a boolean"
            ))),
            None => Err(contract_violation_error(format!(
                "canonical field {name} is missing from the captured terminal fields"
            ))),
        }
    }

    fn require_non_empty_text_value(
        fields: &BTreeMap<String, TopLevelValue>,
        name: &str,
    ) -> Result<(), SearchError> {
        let value = top_level_text(fields, name)?;
        if value.trim().is_empty() {
            return Err(contract_violation_error(format!(
                "canonical field {name} must be non-empty text"
            )));
        }
        Ok(())
    }

    fn reject_field(
        fields: &BTreeMap<String, TopLevelValue>,
        name: &str,
    ) -> Result<(), SearchError> {
        if fields.contains_key(name) {
            return Err(contract_violation_error(format!(
                "canonical field {name} is forbidden for this terminal status"
            )));
        }
        Ok(())
    }

    /// Strict canonical-JSON validator for the frozen A2 document field sets.
    struct CanonicalValidator<'a> {
        bytes: &'a [u8],
        position: usize,
        parsed: ParsedDocument,
    }

    impl<'a> CanonicalValidator<'a> {
        fn new(bytes: &'a [u8]) -> Self {
            Self {
                bytes,
                position: 0,
                parsed: ParsedDocument::default(),
            }
        }

        fn validate(mut self, set: &FieldSet) -> Result<ParsedDocument, SearchError> {
            self.parse_object(set, 0)?;
            if self.position != self.bytes.len() {
                return Err(self.fail("trailing bytes after canonical object"));
            }
            Ok(self.parsed)
        }

        fn fail(&self, detail: &str) -> SearchError {
            contract_violation_error(format!("{detail} at byte {}", self.position))
        }

        fn peek(&self) -> Option<u8> {
            self.bytes.get(self.position).copied()
        }

        fn bump(&mut self) -> Result<u8, SearchError> {
            let byte = self.peek().ok_or_else(|| self.fail("unexpected end of canonical input"))?;
            self.position += 1;
            Ok(byte)
        }

        fn expect(&mut self, expected: u8) -> Result<(), SearchError> {
            let actual = self.bump()?;
            if actual != expected {
                return Err(self.fail("unexpected canonical separator"));
            }
            Ok(())
        }

        fn parse_object(&mut self, set: &FieldSet, depth: usize) -> Result<(), SearchError> {
            if depth > MAX_CANONICAL_JSON_DEPTH {
                return Err(self.fail("canonical object exceeds maximum depth"));
            }
            self.expect(b'{')?;
            let mut seen = vec![false; set.names.len()];
            let mut last_key: Option<Vec<u8>> = None;
            if self.peek() == Some(b'}') {
                self.position += 1;
            } else {
                loop {
                    let key = self.parse_key()?;
                    if key.is_empty() || !key.is_ascii() {
                        return Err(self.fail("canonical key is not non-empty ASCII"));
                    }
                    if let Some(previous) = &last_key {
                        if previous >= &key {
                            return Err(self.fail("canonical keys are not strictly ordered"));
                        }
                    }
                    last_key = Some(key.clone());
                    let key_text = std::str::from_utf8(&key)
                        .map_err(|_| self.fail("canonical key is not UTF-8"))?
                        .to_owned();
                    let kind = set
                        .kind_of(&key_text)
                        .ok_or_else(|| self.fail("canonical object contains an unknown field"))?;
                    let index = set
                        .names
                        .iter()
                        .position(|name| name.as_bytes() == key.as_slice())
                        .ok_or_else(|| self.fail("canonical field index missing"))?;
                    if seen[index] {
                        return Err(self.fail("canonical object contains a duplicate field"));
                    }
                    seen[index] = true;
                    self.expect(b':')?;
                    match kind {
                        FieldKind::Text => {
                            let text = self.parse_string()?;
                            self.capture(depth, &key_text, TopLevelValue::Text(text));
                        }
                        FieldKind::NullableText => {
                            if self.peek() == Some(b'n') {
                                self.parse_null()?;
                                self.capture(depth, &key_text, TopLevelValue::Null);
                            } else {
                                let text = self.parse_string()?;
                                self.capture(depth, &key_text, TopLevelValue::Text(text));
                            }
                        }
                        FieldKind::HexDigest => {
                            let text = self.parse_string()?;
                            if !is_lowercase_hex_digest(&text) {
                                return Err(self.fail("canonical digest is not 64 lowercase hex"));
                            }
                            // ACD2: digests are captured as text at depth 0 so
                            // the terminal reader can recover the admission
                            // token and the referenced document digests that it
                            // must verify. Validation is unchanged: the value
                            // must still be 64 lowercase hex bytes.
                            self.capture(depth, &key_text, TopLevelValue::Text(text));
                        }
                        FieldKind::NullableHexDigest => {
                            if self.peek() == Some(b'n') {
                                self.parse_null()?;
                                self.capture(depth, &key_text, TopLevelValue::Null);
                            } else {
                                let text = self.parse_string()?;
                                if !is_lowercase_hex_digest(&text) {
                                    return Err(self.fail("canonical digest is not 64 lowercase hex"));
                                }
                                self.capture(depth, &key_text, TopLevelValue::Text(text));
                            }
                        }
                        FieldKind::Integer => {
                            let value = self.parse_integer()?;
                            self.capture_counter_pair_cap(depth, &key_text, Some(value));
                        }
                        FieldKind::NullableInteger => {
                            if self.peek() == Some(b'n') {
                                self.parse_null()?;
                                self.capture_counter_pair_cap(depth, &key_text, None);
                            } else {
                                let value = self.parse_integer()?;
                                self.capture_counter_pair_cap(depth, &key_text, Some(value));
                            }
                        }
                        FieldKind::Bool => {
                            let value = self.parse_bool()?;
                            self.capture(depth, &key_text, TopLevelValue::Bool(value));
                        }
                        FieldKind::Null => {
                            self.parse_null()?;
                            self.capture(depth, &key_text, TopLevelValue::Null);
                        }
                        FieldKind::Object => {
                            self.parse_object(&ACTUAL_COUNTER_SET, depth + 1)?;
                        }
                        FieldKind::ObjectFailure => {
                            self.parse_object(&ACTUAL_COUNTER_FAILURE_SET, depth + 1)?;
                        }
                    }
                    match self.peek() {
                        Some(b',') => {
                            self.position += 1;
                        }
                        Some(b'}') => {
                            self.position += 1;
                            break;
                        }
                        _ => return Err(self.fail("canonical object is malformed")),
                    }
                }
            }
            if seen.iter().any(|present| !present) {
                return Err(self.fail("canonical object is missing a required field"));
            }
            Ok(())
        }

        fn capture(&mut self, depth: usize, key: &str, value: TopLevelValue) {
            if depth == 0 {
                self.parsed.top_level.insert(key.to_owned(), value);
            }
        }

        fn capture_counter_pair_cap(&mut self, depth: usize, key: &str, value: Option<u64>) {
            if depth == 1 && key == "pair_cap" {
                self.parsed.counter_pair_cap = Some(value);
            }
        }

        fn parse_key(&mut self) -> Result<Vec<u8>, SearchError> {
            let text = self.parse_string()?;
            Ok(text.into_bytes())
        }

        fn parse_string(&mut self) -> Result<String, SearchError> {
            self.expect(b'"')?;
            let mut output = Vec::new();
            loop {
                let byte = self.bump()?;
                match byte {
                    b'"' => break,
                    b'\\' => {
                        let escape = self.bump()?;
                        match escape {
                            b'"' => output.push(b'"'),
                            b'\\' => output.push(b'\\'),
                            b'/' => output.push(b'/'),
                            b'b' => output.push(0x08),
                            b'f' => output.push(0x0c),
                            b'n' => output.push(b'\n'),
                            b'r' => output.push(b'\r'),
                            b't' => output.push(b'\t'),
                            b'u' => {
                                let mut code = 0u32;
                                for _ in 0..4 {
                                    let digit = self.bump()?;
                                    let value = match digit {
                                        b'0'..=b'9' => u32::from(digit - b'0'),
                                        b'a'..=b'f' => u32::from(digit - b'a' + 10),
                                        b'A'..=b'F' => u32::from(digit - b'A' + 10),
                                        _ => return Err(self.fail("invalid unicode escape")),
                                    };
                                    code = code * 16 + value;
                                }
                                let character = char::from_u32(code)
                                    .ok_or_else(|| self.fail("invalid unicode scalar"))?;
                                let mut buffer = [0u8; 4];
                                output.extend_from_slice(character.encode_utf8(&mut buffer).as_bytes());
                            }
                            _ => return Err(self.fail("invalid canonical escape")),
                        }
                    }
                    0x00..=0x1f => return Err(self.fail("unescaped control byte in canonical string")),
                    _ => output.push(byte),
                }
            }
            String::from_utf8(output).map_err(|_| self.fail("canonical string is not UTF-8"))
        }

        fn parse_integer(&mut self) -> Result<u64, SearchError> {
            let start = self.position;
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.position += 1;
            }
            if start == self.position {
                return Err(self.fail("canonical integer is empty"));
            }
            let bytes: &'a [u8] = self.bytes;
            let digits = &bytes[start..self.position];
            if digits.len() > 1 && digits[0] == b'0' {
                return Err(self.fail("canonical integer has a leading zero"));
            }
            let mut value = 0u64;
            for &digit in digits {
                value = value
                    .checked_mul(10)
                    .ok_or_else(|| self.fail("canonical integer overflows u64"))?;
                value = value
                    .checked_add(u64::from(digit - b'0'))
                    .ok_or_else(|| self.fail("canonical integer overflows u64"))?;
            }
            Ok(value)
        }

        fn parse_bool(&mut self) -> Result<bool, SearchError> {
            if self.bytes[self.position..].starts_with(b"true") {
                self.position += 4;
                Ok(true)
            } else if self.bytes[self.position..].starts_with(b"false") {
                self.position += 5;
                Ok(false)
            } else {
                Err(self.fail("canonical boolean is invalid"))
            }
        }

        fn parse_null(&mut self) -> Result<(), SearchError> {
            if self.bytes[self.position..].starts_with(b"null") {
                self.position += 4;
                Ok(())
            } else {
                Err(self.fail("canonical null is invalid"))
            }
        }
    }

    fn is_lowercase_hex_digest(text: &str) -> bool {
        text.len() == 64
            && text
                .bytes()
                .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    }

    #[cfg(test)]
    mod terminal_semantics_tests {
        use std::collections::BTreeMap;

        use super::*;

        fn digest_hex() -> String {
            "11".repeat(32)
        }

        fn text(value: &str) -> String {
            format!("\"{value}\"")
        }

        fn canonical(fields: &[(&str, String)]) -> String {
            let mut map = BTreeMap::new();
            for (name, value) in fields {
                map.insert(*name, value.clone());
            }
            let body = map
                .into_iter()
                .map(|(name, value)| format!("\"{name}\":{value}"))
                .collect::<Vec<_>>()
                .join(",");
            format!("{{{body}}}")
        }

        fn counters(pair_cap: &str) -> String {
            canonical(&[
                ("coarse_candidates_scored", "64".to_owned()),
                ("coarse_ligand_atom_ops", "6144".to_owned()),
                ("coarse_receptor_overlap_checks", "41472".to_owned()),
                ("detailed_atom_pair_checks", "0".to_owned()),
                ("detailed_candidates_scored", "0".to_owned()),
                ("pair_cap", pair_cap.to_owned()),
                ("placement_attempts", "64".to_owned()),
                ("placement_failures", "0".to_owned()),
                ("placement_pair_checks", "0".to_owned()),
                ("placement_successes", "64".to_owned()),
                ("placement_transforms", "64".to_owned()),
                ("selector_pair_checks_reserved", "41472".to_owned()),
                ("selector_pair_checks_total", "0".to_owned()),
            ])
        }

        fn failure_receipt(
            terminal_status: &str,
            receipt_kind: &str,
            failure_reason: &str,
            error_message: &str,
            pair_cap: &str,
            extra: &[(&str, String)],
        ) -> String {
            let digest = text(&digest_hex());
            let mut fields: Vec<(&str, String)> = vec![
                ("admission_token_sha256", digest.clone()),
                ("actual_counters", counters(pair_cap)),
                ("binary_sha256", digest.clone()),
                ("config_sha256", digest.clone()),
                ("coordinates_sha256", "null".to_owned()),
                ("created_at", text("2026-12-04T00:00:00Z")),
                ("encoder_manifest_sha256", digest.clone()),
                ("error_code", text("CompositeWorkLimit")),
                ("error_message", text(error_message)),
                ("failed_at_stage", text("detailed_selection")),
                ("failure_reason", text(failure_reason)),
                ("feature_manifest_sha256", digest.clone()),
                ("ledger_sha256", digest.clone()),
                ("metadata_sha256", "null".to_owned()),
                ("partial_snapshot_sha256", "null".to_owned()),
                ("receipt_kind", text(receipt_kind)),
                ("receipt_schema_version", text(SELECTION_RECEIPT_SCHEMA_VERSION)),
                ("search_input_sha256", digest.clone()),
                ("source_closure_sha256", digest.clone()),
                ("source_seed", digest),
                ("terminal_status", text(terminal_status)),
            ];
            for (name, value) in extra {
                if let Some(slot) = fields.iter_mut().find(|(field, _)| field == name) {
                    slot.1 = value.clone();
                } else {
                    fields.push((*name, value.clone()));
                }
            }
            canonical(&fields)
        }

        fn reject(family: DocumentFamily, set: &FieldSet, json: &str) -> String {
            verify_document(family, set, json, "test document")
                .expect_err("test document must be rejected")
                .detail()
                .to_owned()
        }

        #[test]
        fn failure_receipt_status_specific_contract_is_accepted() {
            for (status, kind) in [
                ("FAILURE", "FAILURE_RECEIPT"),
                ("CONTRACT_VIOLATION", "CONTRACT_VIOLATION_RECEIPT"),
                ("ABORTED", "ABORTED_RECEIPT"),
            ] {
                let json = failure_receipt(
                    status,
                    kind,
                    "CompositeWorkLimit: cap exceeded",
                    "cap exceeded",
                    "41473",
                    &[],
                );
                verify_document(
                    DocumentFamily::FailureReceipt,
                    &RECEIPT_FAILURE_SET,
                    &json,
                    "failure receipt",
                )
                .expect("status-specific failure receipt must validate");
            }
        }

        #[test]
        fn failure_receipt_requires_non_null_non_empty_failure_reason() {
            let empty_reason = failure_receipt(
                "FAILURE",
                "FAILURE_RECEIPT",
                "",
                "cap exceeded",
                "41473",
                &[],
            );
            assert!(empty_reason.contains("\"failure_reason\":\"\""));
            assert!(
                reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &empty_reason)
                    .contains("non-empty")
            );
            let null_reason = empty_reason.replace(
                "\"failure_reason\":\"\"",
                "\"failure_reason\":null",
            );
            assert!(null_reason.contains("\"failure_reason\":null"));
            assert!(!reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &null_reason)
                .is_empty());
        }

        #[test]
        fn failure_receipt_rejects_success_status_and_mismatched_kind() {
            let success_status = failure_receipt(
                "SUCCESS",
                "FAILURE_RECEIPT",
                "CompositeWorkLimit: cap exceeded",
                "cap exceeded",
                "41473",
                &[],
            );
            assert!(reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &success_status)
                .contains("must not be SUCCESS"));
            let mismatched_kind = failure_receipt(
                "FAILURE",
                "ABORTED_RECEIPT",
                "CompositeWorkLimit: cap exceeded",
                "cap exceeded",
                "41473",
                &[],
            );
            assert!(reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &mismatched_kind)
                .contains("receipt_kind"));
        }

        #[test]
        fn failure_receipt_rejects_empty_error_triple() {
            let json = failure_receipt(
                "FAILURE",
                "FAILURE_RECEIPT",
                "CompositeWorkLimit: cap exceeded",
                "",
                "41473",
                &[],
            );
            assert!(reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &json)
                .contains("error_message"));
        }

        #[test]
        fn failure_receipt_rejects_zero_pair_cap_and_success_shaped_fields() {
            let zero_cap = failure_receipt(
                "FAILURE",
                "FAILURE_RECEIPT",
                "CompositeWorkLimit: cap exceeded",
                "cap exceeded",
                "0",
                &[],
            );
            assert!(reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &zero_cap)
                .contains("pair_cap"));
            let success_field = failure_receipt(
                "FAILURE",
                "FAILURE_RECEIPT",
                "CompositeWorkLimit: cap exceeded",
                "cap exceeded",
                "41473",
                &[("success", "true".to_owned())],
            );
            assert!(!reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &success_field)
                .is_empty());
        }

        #[test]
        fn failure_receipt_rejects_null_ledger_binding() {
            let null_ledger = failure_receipt(
                "FAILURE",
                "FAILURE_RECEIPT",
                "CompositeWorkLimit: cap exceeded",
                "cap exceeded",
                "41473",
                &[("ledger_sha256", "null".to_owned())],
            );
            let detail = reject(DocumentFamily::FailureReceipt, &RECEIPT_FAILURE_SET, &null_ledger);
            assert!(detail.contains("canonical"), "unexpected rejection detail: {detail}");
        }

        fn sample_success(pair_cap: u64, reserved: u64) -> SelectionSuccess {
            SelectionSuccess {
                rows: Vec::new(),
                coarse_indices: Vec::new(),
                refinement_indices: Vec::new(),
                coarse_scores: Vec::new(),
                detailed_scores: Vec::new(),
                counters: SelectionCounters::default(),
                pair_cap,
                pair_checks_reserved: reserved,
                config_sha256: [0x31; 32],
                input_sha256: [0x32; 32],
                coordinates_sha256: [0x33; 32],
                identity_keys_sha256: [0x34; 32],
                slot_indices_sha256: [0x35; 32],
                native_indices_sha256: [0x36; 32],
                selection_scores_sha256: [0x37; 32],
                signal_metadata_sha256: [0x38; 32],
                source_seed: [0x39; 32],
            }
        }

        fn sample_provenance() -> SelectionProvenance {
            SelectionProvenance {
                binary_sha256: [0x41; 32],
                source_closure_sha256: [0x42; 32],
                feature_manifest_sha256: [0x43; 32],
                encoder_manifest_sha256: [0x44; 32],
            }
        }

        #[test]
        fn success_documents_keep_their_status_contract() {
            let token = [0x51; 32];
            let provenance = sample_provenance();
            let success = sample_success(15_000_000, 2_032_128);
            let metadata = metadata_document(token, &provenance, &success)
                .expect("success metadata must validate");
            let ledger = success_ledger_document(token, &provenance, &success, &metadata, "2026-12-04T00:00:00Z")
                .expect("success ledger must validate");
            assert!(ledger.json.contains("\"pair_cap\":15000000"));
            assert!(ledger.json.contains("\"selector_pair_checks_reserved\":2032128"));
            let receipt = success_receipt_document(
                token,
                &provenance,
                &success,
                &metadata,
                &ledger,
                "2026-12-04T00:00:00Z",
            )
            .expect("success receipt must validate");
            assert!(receipt.json.contains("\"failure_reason\":null"));
            assert!(receipt.json.contains("\"success\":true"));

            let dirty_receipt = receipt
                .json
                .replace("\"failure_reason\":null", "\"failure_reason\":\"leak\"");
            assert!(reject(DocumentFamily::SuccessReceipt, &RECEIPT_SET, &dirty_receipt)
                .contains("null"));
            let dirty_status = receipt
                .json
                .replace("\"terminal_status\":\"SUCCESS\"", "\"terminal_status\":\"FAILURE\"");
            assert!(
                reject(DocumentFamily::SuccessReceipt, &RECEIPT_SET, &dirty_status)
                    .contains("required")
            );
            let dirty_success = receipt
                .json
                .replace("\"success\":true", "\"success\":false");
            assert!(
                reject(DocumentFamily::SuccessReceipt, &RECEIPT_SET, &dirty_success)
                    .contains("required")
            );
            let dirty_ledger = ledger.json.replace(
                "\"terminal_status\":\"SUCCESS\"",
                "\"terminal_status\":\"FAILURE\"",
            );
            assert!(
                reject(DocumentFamily::SuccessLedger, &LEDGER_SET, &dirty_ledger)
                    .contains("required")
            );
        }

        /// The concurrent-winner classification must come from the documented
        /// EXIST mapping, not from a generic "create " prefix: only EEXIST is a
        /// pre-creation failure, every other errno may have created the path.
        #[test]
        fn claim_creation_failure_classification_distinguishes_exist_from_open_failure() {
            assert!(claim_create_errno_conflict(Errno::EXIST));
            assert!(!claim_create_errno_conflict(Errno::NOENT));
            assert!(!claim_create_errno_conflict(Errno::IO));
        }

        /// D05: every individual document hash is valid, but receipt and ledger
        /// point at different metadata digests. The reference verifier must
        /// reject the relationship, not the per-document hashes.
        #[test]
        fn cross_document_metadata_mismatch_is_rejected_after_hashes_are_rebuilt() {
            let root = std::env::temp_dir().join(format!(
                "o24-r41-d05-{}-{}",
                std::process::id(),
                unique_lock_suffix()
            ));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(&root).expect("d05 root");
            let run_dir = root.join("run");
            std::fs::create_dir_all(&run_dir).expect("d05 run directory");
            let token = [0x51u8; 32];
            let provenance = sample_provenance();
            let success = sample_success(15_000_000, 2_032_128);
            let created = "2026-12-05T00:00:00Z";
            let metadata = metadata_document(token, &provenance, &success)
                .expect("metadata");
            let ledger = success_ledger_document(token, &provenance, &success, &metadata, created)
                .expect("ledger");
            let receipt = success_receipt_document(
                token, &provenance, &success, &metadata, &ledger, created,
            )
            .expect("receipt");
            let envelope = envelope_document(&receipt).expect("envelope");
            let payload_value = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                success.source_seed,
                Some(&run_dir),
                None,
                None,
                None,
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt.sha256),
                None,
                created,
            );
            let payload_text =
                canonical_text_or_error(&payload_value, "event payload").expect("payload text");
            let payload_sha =
                selection_digest(EVENT_PAYLOAD_DOMAIN, payload_text.as_bytes());
            let marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt.sha256),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(payload_sha),
                created,
            );
            let marker_text =
                canonical_text_or_error(&marker, "terminal commit").expect("marker text");
            let write = |name: &str, text: &str| {
                std::fs::write(run_dir.join(name), text.as_bytes()).expect("write d05 document")
            };
            write(RUN_FILE_METADATA, &metadata.json);
            write(RUN_FILE_LEDGER, &ledger.json);
            write(RUN_FILE_RECEIPT, &receipt.json);
            write(RUN_FILE_ENVELOPE, &envelope.json);
            write(RUN_FILE_EVENT_PAYLOAD, &payload_text);
            write(TERMINAL_COMMIT_FILE, &marker_text);
            let run = PinnedDirectory::open(&run_dir, &root).expect("run handle");
            read_terminal_commit(&run, &root, Some(token))
                .expect("control DAG must verify")
                .expect("control marker exists");

            let foreign_metadata = hex_digest([0x99u8; 32]);
            let receipt_text = receipt
                .json
                .replace(&hex_digest(metadata.sha256), &foreign_metadata);
            assert_ne!(receipt_text, receipt.json, "receipt must actually change");
            verify_document(
                DocumentFamily::SuccessReceipt,
                &RECEIPT_SET,
                &receipt_text,
                "mutated receipt",
            )
            .expect("mutated receipt still validates on its own");
            let receipt_sha = selection_digest(RECEIPT_DOMAIN, receipt_text.as_bytes());
            let envelope_value = json_object(vec![
                ("schema", json_text(ENVELOPE_SCHEMA)),
                ("domain", json_text(ENVELOPE_DOMAIN)),
                ("receipt_sha256", json_hex(receipt_sha)),
            ]);
            let envelope_text =
                canonical_text_or_error(&envelope_value, "envelope").expect("envelope text");
            let envelope_sha = selection_digest(ENVELOPE_DOMAIN, envelope_text.as_bytes());
            let payload_value = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                success.source_seed,
                Some(&run_dir),
                None,
                None,
                None,
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt_sha),
                None,
                created,
            );
            let payload_text =
                canonical_text_or_error(&payload_value, "event payload").expect("payload text");
            let payload_sha =
                selection_digest(EVENT_PAYLOAD_DOMAIN, payload_text.as_bytes());
            let marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt_sha),
                Some(ledger.sha256),
                Some(envelope_sha),
                Some(payload_sha),
                created,
            );
            let marker_text =
                canonical_text_or_error(&marker, "terminal commit").expect("marker text");
            write(RUN_FILE_RECEIPT, &receipt_text);
            write(RUN_FILE_ENVELOPE, &envelope_text);
            write(RUN_FILE_EVENT_PAYLOAD, &payload_text);
            write(TERMINAL_COMMIT_FILE, &marker_text);
            let error = read_terminal_commit(&run, &root, Some(token))
                .err()
                .expect("receipt/ledger metadata disagreement must be rejected");
            assert!(
                error.detail().contains("metadata_sha256"),
                "unexpected rejection: {}",
                error.detail()
            );
            let _ = std::fs::remove_dir_all(&root);
        }

        /// Metadata must describe the same run as the receipt and ledger even
        /// when every document hash and parent reference is rebuilt. Only the
        /// metadata `source_seed` value changes here; the receipt and ledger
        /// keep the original seed and bind the new metadata digest.
        #[test]
        fn metadata_execution_identity_mismatch_is_rejected_after_hashes_are_rebuilt() {
            let root = std::env::temp_dir().join(format!(
                "o24-r41-metadata-identity-{}-{}",
                std::process::id(),
                unique_lock_suffix()
            ));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(&root).expect("metadata root");
            let run_dir = root.join("run");
            std::fs::create_dir_all(&run_dir).expect("metadata run directory");
            let token = [0x71u8; 32];
            let provenance = sample_provenance();
            let success = sample_success(15_000_000, 2_032_128);
            let created = "2026-12-05T00:00:00Z";
            let metadata = metadata_document(token, &provenance, &success)
                .expect("metadata");
            let original_seed = hex_digest(success.source_seed);
            let foreign_seed = hex_digest([0x99u8; 32]);
            let metadata_json = metadata.json.replace(&original_seed, &foreign_seed);
            assert_ne!(metadata_json, metadata.json, "metadata must actually change");
            let metadata = SelectionMetadata {
                sha256: selection_digest(METADATA_DOMAIN, metadata_json.as_bytes()),
                json: metadata_json,
            };
            let ledger = success_ledger_document(token, &provenance, &success, &metadata, created)
                .expect("ledger");
            let receipt = success_receipt_document(
                token, &provenance, &success, &metadata, &ledger, created,
            )
            .expect("receipt");
            let envelope = envelope_document(&receipt).expect("envelope");
            let payload_value = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                success.source_seed,
                Some(&run_dir),
                None,
                None,
                None,
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt.sha256),
                None,
                created,
            );
            let payload_text =
                canonical_text_or_error(&payload_value, "event payload").expect("payload text");
            let payload_sha =
                selection_digest(EVENT_PAYLOAD_DOMAIN, payload_text.as_bytes());
            let marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt.sha256),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(payload_sha),
                created,
            );
            let marker_text =
                canonical_text_or_error(&marker, "terminal commit").expect("marker text");
            let write = |name: &str, text: &str| {
                std::fs::write(run_dir.join(name), text.as_bytes()).expect("write metadata document")
            };
            write(RUN_FILE_METADATA, &metadata.json);
            write(RUN_FILE_LEDGER, &ledger.json);
            write(RUN_FILE_RECEIPT, &receipt.json);
            write(RUN_FILE_ENVELOPE, &envelope.json);
            write(RUN_FILE_EVENT_PAYLOAD, &payload_text);
            write(TERMINAL_COMMIT_FILE, &marker_text);
            let run = PinnedDirectory::open(&run_dir, &root).expect("run handle");
            let error = read_terminal_commit(&run, &root, Some(token))
                .err()
                .expect("metadata execution identity mismatch must be rejected");
            assert!(
                error.detail().contains("metadata source_seed"),
                "unexpected rejection: {}",
                error.detail()
            );
            let _ = std::fs::remove_dir_all(&root);
        }

        /// The ACD2 event payload also carries the run source seed. Rebuilding
        /// every document digest and marker reference must not hide a payload
        /// that names a different source seed than the receipt and ledger.
        #[test]
        fn event_payload_seed_mismatch_is_rejected_after_hashes_are_rebuilt() {
            let root = std::env::temp_dir().join(format!(
                "o24-r41-payload-seed-{}-{}",
                std::process::id(),
                unique_lock_suffix()
            ));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(&root).expect("payload seed root");
            let run_dir = root.join("run");
            std::fs::create_dir_all(&run_dir).expect("payload seed run directory");
            let token = [0x72u8; 32];
            let provenance = sample_provenance();
            let success = sample_success(15_000_000, 2_032_128);
            let created = "2026-12-05T00:00:00Z";
            let metadata = metadata_document(token, &provenance, &success).expect("metadata");
            let ledger = success_ledger_document(token, &provenance, &success, &metadata, created)
                .expect("ledger");
            let receipt = success_receipt_document(
                token, &provenance, &success, &metadata, &ledger, created,
            )
            .expect("receipt");
            let envelope = envelope_document(&receipt).expect("envelope");
            let control_payload = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                success.source_seed,
                Some(&run_dir),
                None,
                None,
                None,
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt.sha256),
                None,
                created,
            );
            let control_text =
                canonical_text_or_error(&control_payload, "event payload").expect("control payload");
            let control_sha = selection_digest(EVENT_PAYLOAD_DOMAIN, control_text.as_bytes());
            let control_marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt.sha256),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(control_sha),
                created,
            );
            let control_marker_text = canonical_text_or_error(&control_marker, "terminal commit")
                .expect("control marker");
            let write = |name: &str, text: &str| {
                std::fs::write(run_dir.join(name), text.as_bytes()).expect("write payload seed document")
            };
            write(RUN_FILE_METADATA, &metadata.json);
            write(RUN_FILE_LEDGER, &ledger.json);
            write(RUN_FILE_RECEIPT, &receipt.json);
            write(RUN_FILE_ENVELOPE, &envelope.json);
            write(RUN_FILE_EVENT_PAYLOAD, &control_text);
            write(TERMINAL_COMMIT_FILE, &control_marker_text);
            let run = PinnedDirectory::open(&run_dir, &root).expect("run handle");
            read_terminal_commit(&run, &root, Some(token))
                .expect("control DAG must verify")
                .expect("control marker exists");

            let foreign_payload = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                [0x99u8; 32],
                Some(&run_dir),
                None,
                None,
                None,
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt.sha256),
                None,
                created,
            );
            let foreign_text = canonical_text_or_error(&foreign_payload, "event payload")
                .expect("foreign payload");
            let foreign_sha = selection_digest(EVENT_PAYLOAD_DOMAIN, foreign_text.as_bytes());
            let foreign_marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt.sha256),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(foreign_sha),
                created,
            );
            let foreign_marker_text = canonical_text_or_error(&foreign_marker, "terminal commit")
                .expect("foreign marker");
            write(RUN_FILE_EVENT_PAYLOAD, &foreign_text);
            write(TERMINAL_COMMIT_FILE, &foreign_marker_text);
            let error = read_terminal_commit(&run, &root, Some(token))
                .err()
                .expect("event payload seed mismatch must be rejected");
            assert!(
                error.detail().contains("event payload source_seed"),
                "unexpected rejection: {}",
                error.detail()
            );
            let _ = std::fs::remove_dir_all(&root);
        }

        /// D09: a SUCCESS terminal commit must not bind a partial snapshot even
        /// when receipt and payload agree and every higher digest is rebuilt.
        /// The unmodified DAG is accepted first, so the rejection is caused by
        /// the success/partial contract rather than by a broken reference.
        #[test]
        fn success_marker_must_not_bind_partial_snapshot_after_hashes_are_rebuilt() {
            let root = std::env::temp_dir().join(format!(
                "o24-r41-d09-{}-{}",
                std::process::id(),
                unique_lock_suffix()
            ));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(&root).expect("d09 root");
            let run_dir = root.join("run");
            std::fs::create_dir_all(&run_dir).expect("d09 run directory");
            let token = [0x52u8; 32];
            let provenance = sample_provenance();
            let success = sample_success(15_000_000, 2_032_128);
            let created = "2026-12-05T00:00:00Z";
            let metadata = metadata_document(token, &provenance, &success)
                .expect("metadata");
            let ledger = success_ledger_document(token, &provenance, &success, &metadata, created)
                .expect("ledger");
            let receipt = success_receipt_document(
                token, &provenance, &success, &metadata, &ledger, created,
            )
            .expect("receipt");
            let envelope = envelope_document(&receipt).expect("envelope");
            let payload_value = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                success.source_seed,
                Some(&run_dir),
                None,
                None,
                None,
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt.sha256),
                None,
                created,
            );
            let payload_text =
                canonical_text_or_error(&payload_value, "event payload").expect("payload text");
            let payload_sha =
                selection_digest(EVENT_PAYLOAD_DOMAIN, payload_text.as_bytes());
            let marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt.sha256),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(payload_sha),
                created,
            );
            let marker_text =
                canonical_text_or_error(&marker, "terminal commit").expect("marker text");
            let write = |name: &str, text: &str| {
                std::fs::write(run_dir.join(name), text.as_bytes()).expect("write d09 document")
            };
            write(RUN_FILE_METADATA, &metadata.json);
            write(RUN_FILE_LEDGER, &ledger.json);
            write(RUN_FILE_RECEIPT, &receipt.json);
            write(RUN_FILE_ENVELOPE, &envelope.json);
            write(RUN_FILE_EVENT_PAYLOAD, &payload_text);
            write(TERMINAL_COMMIT_FILE, &marker_text);
            let run = PinnedDirectory::open(&run_dir, &root).expect("run handle");
            read_terminal_commit(&run, &root, Some(token))
                .expect("control DAG must verify")
                .expect("control marker exists");

            let partial = [0x77u8; 32];
            let partial_text = format!("\"partial_snapshot_sha256\":\"{}\"", hex_digest(partial));

            // First rejection point: the SUCCESS receipt schema forbids a
            // non-null partial digest. This is checked before any DAG relation.
            let receipt_text = receipt
                .json
                .replace("\"partial_snapshot_sha256\":null", &partial_text);
            assert_ne!(receipt_text, receipt.json, "receipt must actually change");
            let receipt_error = verify_document(
                DocumentFamily::SuccessReceipt,
                &RECEIPT_SET,
                &receipt_text,
                "mutated success receipt",
            )
            .expect_err("a SUCCESS receipt must reject a non-null partial digest");
            assert!(
                receipt_error.detail().contains("null"),
                "unexpected receipt rejection: {}",
                receipt_error.detail()
            );

            // Second rejection point: the receipt stays null, but the event
            // payload binds a partial digest and the marker is rebuilt over the
            // modified payload. The success/partial contract must reject it.
            let payload_value = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                success.source_seed,
                Some(&run_dir),
                None,
                None,
                Some(partial),
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt.sha256),
                None,
                created,
            );
            let payload_text =
                canonical_text_or_error(&payload_value, "event payload").expect("payload text");
            let payload_sha =
                selection_digest(EVENT_PAYLOAD_DOMAIN, payload_text.as_bytes());
            let marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt.sha256),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(payload_sha),
                created,
            );
            let marker_text =
                canonical_text_or_error(&marker, "terminal commit").expect("marker text");
            write(RUN_FILE_EVENT_PAYLOAD, &payload_text);
            write(TERMINAL_COMMIT_FILE, &marker_text);
            let error = read_terminal_commit(&run, &root, Some(token))
                .err()
                .expect("a SUCCESS marker must not bind a partial snapshot");
            assert!(
                error.detail().contains("must not bind partial_snapshot_sha256"),
                "unexpected rejection: {}",
                error.detail()
            );
            let _ = std::fs::remove_dir_all(&root);
        }

        /// D13: the shared publish boundary must verify the DAG before the
        /// marker exists. A bad reference returns an error and writes nothing;
        /// the same fixture with corrected references publishes the marker.
        #[test]
        fn terminal_marker_is_not_published_when_dag_verification_fails() {
            let root = std::env::temp_dir().join(format!(
                "o24-r41-d13-{}-{}",
                std::process::id(),
                unique_lock_suffix()
            ));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(&root).expect("d13 root");
            let run_dir = root.join("run");
            std::fs::create_dir_all(&run_dir).expect("d13 run directory");
            let token = [0x52u8; 32];
            let provenance = sample_provenance();
            let success = sample_success(15_000_000, 2_032_128);
            let created = "2026-12-05T00:00:00Z";
            let metadata = metadata_document(token, &provenance, &success)
                .expect("metadata");
            let ledger = success_ledger_document(token, &provenance, &success, &metadata, created)
                .expect("ledger");
            let receipt = success_receipt_document(
                token, &provenance, &success, &metadata, &ledger, created,
            )
            .expect("receipt");
            let envelope = envelope_document(&receipt).expect("envelope");
            let payload_value = event_payload_document(
                "SUCCESS_TERMINAL",
                SelectionTerminalStatus::Success,
                token,
                success.source_seed,
                Some(&run_dir),
                None,
                None,
                None,
                Some(ledger.sha256),
                Some(ledger.sha256),
                Some(receipt.sha256),
                None,
                created,
            );
            let payload_text =
                canonical_text_or_error(&payload_value, "event payload").expect("payload text");
            let payload_sha =
                selection_digest(EVENT_PAYLOAD_DOMAIN, payload_text.as_bytes());
            for (name, text) in [
                (RUN_FILE_METADATA, metadata.json.as_str()),
                (RUN_FILE_LEDGER, ledger.json.as_str()),
                (RUN_FILE_RECEIPT, receipt.json.as_str()),
                (RUN_FILE_ENVELOPE, envelope.json.as_str()),
                (RUN_FILE_EVENT_PAYLOAD, payload_text.as_str()),
            ] {
                std::fs::write(run_dir.join(name), text.as_bytes()).expect("write d13 document");
            }
            let run = PinnedDirectory::open(&run_dir, &root).expect("run handle");
            let shared = std::sync::Arc::new(run.handle.try_clone().expect("clone run handle"));
            let paths = SelectionRunPaths {
                token,
                root: root.clone(),
                root_handle: shared.clone(),
                runs_handle: shared.clone(),
                staging_parent_handle: shared,
                run_handle: run,
                staging_directory: run_dir.clone(),
                directory: run_dir.clone(),
                staging: RunFiles::under(&run_dir),
                published: RunFiles::under(&run_dir),
                external: root.join(EXTERNAL_LOG_FILE),
                _token_lock: None,
            };
            let bad_marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some([0xAAu8; 32]),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(payload_sha),
                created,
            );
            let error = commit_terminal_marker(&paths, &bad_marker)
                .expect_err("a marker referencing the wrong receipt must not publish");
            assert!(
                error.detail().contains("receipt_sha256"),
                "unexpected rejection: {}",
                error.detail()
            );
            assert!(
                !run_dir.join(TERMINAL_COMMIT_FILE).exists(),
                "the marker must not exist after a failed DAG verification"
            );
            let good_marker = terminal_commit_document(
                token,
                TERMINAL_STATUS_SUCCESS,
                true,
                Some(receipt.sha256),
                Some(ledger.sha256),
                Some(envelope.sha256),
                Some(payload_sha),
                created,
            );
            commit_terminal_marker(&paths, &good_marker).expect("control marker publishes");
            assert!(
                run_dir.join(TERMINAL_COMMIT_FILE).exists(),
                "the control fixture must publish a marker"
            );
            let _ = std::fs::remove_dir_all(&root);
        }
    }

    #[test]
    fn partial_snapshot_parser_accepts_zero_slot_placement_at_writer_layout() {
        let token = [0x22u8; 32];
        let mut bytes = Vec::new();
        bytes.extend_from_slice(PARTIAL_SNAPSHOT_MAGIC);
        bytes.extend_from_slice(&PARTIAL_SNAPSHOT_VERSION.to_be_bytes());
        bytes.extend_from_slice(&2u32.to_be_bytes());
        bytes.extend_from_slice(&7u32.to_be_bytes());
        bytes.push(1);
        bytes.push(1);
        bytes.push(0);
        bytes.extend_from_slice(&token);
        bytes.extend_from_slice(&[0x33u8; 32]);
        bytes.extend_from_slice(&[0x44u8; 32]);
        bytes.extend_from_slice(&[0x55u8; 32]);
        bytes.push(0b0_0001);
        for counter in 1..=PARTIAL_SNAPSHOT_COUNTER_COUNT as u64 {
            bytes.extend_from_slice(&counter.to_be_bytes());
        }
        bytes.extend_from_slice(&0u64.to_be_bytes());
        assert_eq!(bytes.len(), PARTIAL_SNAPSHOT_HEADER_LEN);
        bytes.extend_from_slice(&0u64.to_be_bytes());
        bytes.extend_from_slice(&0u64.to_be_bytes());
        for timestamp in ["start", "finish"] {
            bytes.extend_from_slice(&(timestamp.len() as u64).to_be_bytes());
            bytes.extend_from_slice(timestamp.as_bytes());
        }
        let source_seed = [0x33u8; 32];
        let search_input_sha256 = [0x44u8; 32];
        let config_sha256 = [0x55u8; 32];
        assert_eq!(bytes.len(), PARTIAL_SNAPSHOT_HEADER_LEN + 8 + 8 + 8 + 5 + 8 + 6);
        assert!(verify_partial_snapshot(
            &bytes,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_ok());
        assert!(verify_partial_snapshot(
            &bytes,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("coarse_selection")
        )
        .is_err());

        let mut truncated = bytes.clone();
        truncated.pop();
        assert!(verify_partial_snapshot(
            &truncated,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_err());
        let mut bad_magic = bytes.clone();
        bad_magic[0] = b'X';
        assert!(verify_partial_snapshot(
            &bad_magic,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_err());
        let mut bad_version = bytes.clone();
        bad_version[27..31].copy_from_slice(&2u32.to_be_bytes());
        assert!(verify_partial_snapshot(
            &bad_version,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_err());
        let mut trailing = bytes.clone();
        trailing.push(0);
        assert!(verify_partial_snapshot(
            &trailing,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_err());
    }

    #[test]
    fn partial_snapshot_parser_reads_f64_slot_body_to_exact_end() {
        let token = [0x22u8; 32];
        let source_seed = [0x33u8; 32];
        let search_input_sha256 = [0x44u8; 32];
        let config_sha256 = [0x55u8; 32];
        let mut bytes = Vec::new();
        bytes.extend_from_slice(PARTIAL_SNAPSHOT_MAGIC);
        bytes.extend_from_slice(&PARTIAL_SNAPSHOT_VERSION.to_be_bytes());
        bytes.extend_from_slice(&2u32.to_be_bytes());
        bytes.extend_from_slice(&7u32.to_be_bytes());
        bytes.push(1);
        bytes.push(1);
        bytes.push(0);
        bytes.extend_from_slice(&token);
        bytes.extend_from_slice(&source_seed);
        bytes.extend_from_slice(&search_input_sha256);
        bytes.extend_from_slice(&config_sha256);
        bytes.push(0b1_1111);
        for counter in 1..=PARTIAL_SNAPSHOT_COUNTER_COUNT as u64 {
            bytes.extend_from_slice(&counter.to_be_bytes());
        }
        bytes.extend_from_slice(&1u64.to_be_bytes());
        bytes.extend_from_slice(&0u64.to_be_bytes());
        bytes.extend_from_slice(&3u32.to_be_bytes());
        bytes.extend_from_slice(&5u32.to_be_bytes());
        bytes.extend_from_slice(&7u32.to_be_bytes());
        bytes.push(0);
        bytes.extend_from_slice(&0u32.to_be_bytes());
        bytes.extend_from_slice(&0u32.to_be_bytes());
        bytes.push(2);
        for score in [1.5f64, -2.25, 3.75] {
            bytes.extend_from_slice(&score.to_bits().to_be_bytes());
        }
        bytes.push(1);
        bytes.extend_from_slice(&4.5f64.to_bits().to_be_bytes());
        bytes.extend_from_slice(&2u64.to_be_bytes());
        for coordinate in [0.5f64, -0.25, 1.75, -1.5, 2.5, -3.5] {
            bytes.extend_from_slice(&coordinate.to_bits().to_be_bytes());
        }
        bytes.extend_from_slice(&1u64.to_be_bytes());
        bytes.extend_from_slice(&0u32.to_be_bytes());
        bytes.extend_from_slice(&1u64.to_be_bytes());
        bytes.extend_from_slice(&0u32.to_be_bytes());
        for timestamp in ["start", "finish"] {
            bytes.extend_from_slice(&(timestamp.len() as u64).to_be_bytes());
            bytes.extend_from_slice(timestamp.as_bytes());
        }
        assert!(bytes.len() > PARTIAL_SNAPSHOT_HEADER_LEN);
        assert!(verify_partial_snapshot(
            &bytes,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_ok());
        assert!(verify_partial_snapshot(
            &bytes,
            token,
            "FAILURE",
            [0x99u8; 32],
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_err());
        let mut truncated = bytes.clone();
        truncated.pop();
        assert!(verify_partial_snapshot(
            &truncated,
            token,
            "FAILURE",
            source_seed,
            Some(search_input_sha256),
            Some(config_sha256),
            Some("placement")
        )
        .is_err());
    }

    /// Failure evidence for one run.
    ///
    /// A run that has not been published is completed in its staging directory
    /// and materialised with one atomic rename; a run whose directory is
    /// already published can no longer receive a failure receipt, because the
    /// success documents (or a partial success) already exist and nothing may be
    /// overwritten. That directory is marked `INCOMPLETE` instead.
    fn failure_from_stop(
        paths: &mut SelectionRunPaths,
        selection_stop: SelectionRunStop,
        provenance: &SelectionProvenance,
        started_at: &str,
        finished_at: &str,
    ) -> SelectionFailure {
        if paths.is_published() {
            return failure_from_published_run(paths, selection_stop, started_at, finished_at);
        }
        let failure = failure_from_staged_run(paths, selection_stop, provenance, started_at, finished_at);
        if paths.is_published() {
            failure
        } else {
            failure_from_unpublished_staging(failure, paths)
        }
    }

    /// Mark a run that never reached its final directory as `INCOMPLETE`.
    ///
    /// The staging directory keeps the exact bytes that were written, the
    /// reported file paths are dropped (nothing was materialised) and the marker
    /// records that no success may ever be read from it.
    fn failure_from_unpublished_staging(
        mut failure: SelectionFailure,
        paths: &SelectionRunPaths,
    ) -> SelectionFailure {
        let marker = mark_directory_incomplete(&paths.staging_directory, paths.token, &paths.root);
        let marker_note = match marker {
            Ok(true) => format!(
                "staged run {} was marked {}",
                paths.staging_directory.display(),
                INCOMPLETE_TERMINAL_STATUS
            ),
            Ok(false) => format!(
                "staged run {} already carried a terminal marker",
                paths.staging_directory.display()
            ),
            Err(error) => format!(
                "staged run {} could not be marked {}: {}",
                paths.staging_directory.display(),
                INCOMPLETE_TERMINAL_STATUS,
                error.detail()
            ),
        };
        let resumed = format!(
            "the run directory {} was not materialised; {marker_note}",
            paths.directory.display()
        );
        failure.evidence_written = false;
        failure.evidence_error = Some(match failure.evidence_error.take() {
            Some(existing) => format!("{existing}; {resumed}"),
            None => resumed,
        });
        failure.run_directory = Some(paths.staging_directory.clone());
        failure.partial_snapshot_path = None;
        failure.receipt_path = None;
        failure.ledger_path = None;
        failure.envelope_path = None;
        failure.metadata_path = None;
        failure.failure_ledger_path = None;
        failure
    }

    /// Failure evidence for a run whose directory is already published.
    ///
    /// A published directory with no terminal commit can never be turned into a
    /// failure run: the success documents, or a subset of them, already exist
    /// and `create_new` may not overwrite them. The directory is marked
    /// `INCOMPLETE`, no success is reported and no evidence is claimed written.
    fn failure_from_published_run(
        paths: &SelectionRunPaths,
        selection_stop: SelectionRunStop,
        started_at: &str,
        finished_at: &str,
    ) -> SelectionFailure {
        let SelectionRunStop {
            terminal_status,
            stage,
            error,
            state,
        } = selection_stop;
        let marker_note = match mark_directory_incomplete(&paths.directory, paths.token, &paths.root) {
            Ok(true) => format!(
                "run directory {} had no terminal commit and was marked {}",
                paths.directory.display(),
                INCOMPLETE_TERMINAL_STATUS
            ),
            Ok(false) => format!(
                "run directory {} already carried a terminal marker; it was not modified",
                paths.directory.display()
            ),
            Err(marker_error) => format!(
                "run directory {} had no terminal commit and could not be marked {}: {}",
                paths.directory.display(),
                INCOMPLETE_TERMINAL_STATUS,
                marker_error.detail()
            ),
        };
        SelectionFailure {
            terminal_status,
            receipt_kind: SelectionReceiptKind::for_terminal(terminal_status),
            error,
            failed_at_stage: stage,
            counters: Some(state.counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256: paths.token,
            consumed_token: true,
            run_directory: Some(paths.directory.clone()),
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(paths.external.clone()),
            external_terminal_entry: None,
            external_log_status: SelectionExternalLogStatus::NotAttempted,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::Other,
            evidence_written: false,
            evidence_error: Some(format!(
                "success evidence was materialised but not committed; {marker_note}; no success is reported for this run"
            )),
            started_at: started_at.to_owned(),
            finished_at: finished_at.to_owned(),
        }
    }

    /// Write, publish and commit the failure evidence of a staged run.
    fn failure_from_staged_run(
        paths: &mut SelectionRunPaths,
        selection_stop: SelectionRunStop,
        provenance: &SelectionProvenance,
        started_at: &str,
        finished_at: &str,
    ) -> SelectionFailure {
        let SelectionRunStop {
            terminal_status,
            stage,
            error,
            state,
        } = selection_stop;
        let failure_reason = format!(
            "{}: {}",
            selection_error_code_name(error.code()),
            error.detail()
        );
        let mut evidence_error: Option<String> = None;

        let mut partial_snapshot_path: Option<PathBuf> = None;
        let mut partial_snapshot_sha256: Option<[u8; 32]> = None;
        let mut partial_identity: Option<FileIdentity> = None;
        if stage.retains_partial_snapshot() {
            let bytes = partial_snapshot_bytes(
                paths.token,
                terminal_status,
                stage,
                &state,
                started_at,
                finished_at,
            );
            let digest = sha256_bytes(&bytes);
            match paths
                .run_handle
                .create_file_verified(RUN_FILE_PARTIAL, &paths.root, &bytes)
            {
                Ok((path, identity)) => {
                    partial_snapshot_path = Some(path);
                    partial_snapshot_sha256 = Some(digest);
                    partial_identity = Some(identity);
                }
                Err(write_error) => push_evidence_error(&mut evidence_error, &write_error),
            }
        }

        let counters = state.counters;
        let failure_detail = (stage, &error, partial_snapshot_sha256);

        let metadata_path: Option<PathBuf> = None;
        let metadata_sha256: Option<[u8; 32]> = None;

        // P0-1: the failure ledger is written and verified first. The receipt
        // then binds the digest of the *persisted* ledger, so the evidence DAG
        // stays acyclic (ledger excludes the receipt, receipt binds the ledger,
        // envelope binds the receipt).
        let mut ledger_written = false;
        let mut ledger_document_sha256: Option<[u8; 32]> = None;
        let mut ledger_identity: Option<FileIdentity> = None;
        let ledger_value = failure_ledger_json(
            paths.token,
            terminal_status,
            &failure_reason,
            state.source_seed,
            Some(state.input_sha256),
            Some(state.config_sha256),
            metadata_sha256,
            partial_snapshot_sha256,
            &counters,
            state.pair_cap,
            state.pair_checks_reserved,
            provenance,
            failure_detail,
            finished_at,
        );
        match canonical_json_text(&ledger_value).and_then(|text| {
            verify_document(
                DocumentFamily::FailureLedger,
                &LEDGER_FAILURE_SET,
                &text,
                "failure ledger",
            )?;
            Ok(text)
        }) {
            Ok(text) => match paths
                .run_handle
                .create_file_verified(RUN_FILE_LEDGER, &paths.root, text.as_bytes())
            {
                Ok((_, identity)) => {
                    ledger_written = true;
                    ledger_document_sha256 = Some(selection_digest(LEDGER_DOMAIN, text.as_bytes()));
                    ledger_identity = Some(identity);
                }
                Err(write_error) => push_evidence_error(&mut evidence_error, &write_error),
            },
            Err(json_error) => push_evidence_error(&mut evidence_error, &json_error),
        }

        let mut receipt_path: Option<PathBuf> = None;
        let mut receipt_sha256: Option<[u8; 32]> = None;
        let mut receipt_identity: Option<FileIdentity> = None;
        let receipt_value = failure_receipt_json(
            paths.token,
            terminal_status,
            &failure_reason,
            state.source_seed,
            Some(state.input_sha256),
            Some(state.config_sha256),
            metadata_sha256,
            ledger_document_sha256,
            &counters,
            state.pair_cap,
            state.pair_checks_reserved,
            provenance,
            failure_detail,
            finished_at,
        )
        .and_then(|value| canonical_json_text(&value));
        match receipt_value.and_then(|text| {
            let parsed = verify_document(
                DocumentFamily::FailureReceipt,
                &RECEIPT_FAILURE_SET,
                &text,
                "failure receipt",
            )?;
            let receipt_kind = top_level_text(&parsed.top_level, "receipt_kind")?;
            let expected_kind = SelectionReceiptKind::for_terminal(terminal_status).as_str();
            if receipt_kind != expected_kind {
                return Err(contract_violation_error(format!(
                    "failure receipt receipt_kind {receipt_kind:?} does not match the failure ledger kind {expected_kind:?}"
                )));
            }
            let receipt_status = top_level_text(&parsed.top_level, "terminal_status")?;
            if receipt_status != terminal_status.as_str() {
                return Err(contract_violation_error(format!(
                    "failure receipt terminal_status {receipt_status:?} does not match the failure ledger status {:?}",
                    terminal_status.as_str()
                )));
            }
            let receipt_reason = top_level_text(&parsed.top_level, "failure_reason")?;
            if receipt_reason != failure_reason.as_str() {
                return Err(contract_violation_error(
                    "failure receipt failure_reason does not match the failure ledger reason",
                ));
            }
            Ok(text)
        }) {
            Ok(text) => {
                let digest = selection_digest(RECEIPT_DOMAIN, text.as_bytes());
                match paths
                    .run_handle
                    .create_file_verified(RUN_FILE_RECEIPT, &paths.root, text.as_bytes())
                {
                    Ok((path, identity)) => {
                        receipt_path = Some(path);
                        receipt_sha256 = Some(digest);
                        receipt_identity = Some(identity);
                    }
                    Err(write_error) => push_evidence_error(&mut evidence_error, &write_error),
                }
            }
            Err(json_error) => push_evidence_error(&mut evidence_error, &json_error),
        }

        let mut envelope_path: Option<PathBuf> = None;
        let mut envelope_sha256: Option<[u8; 32]> = None;
        let mut envelope_identity: Option<FileIdentity> = None;
        if let Some(receipt_digest) = receipt_sha256 {
            let envelope_value = json_object(vec![
                ("schema", json_text(ENVELOPE_SCHEMA)),
                ("domain", json_text(ENVELOPE_DOMAIN)),
                ("receipt_sha256", json_hex(receipt_digest)),
            ]);
            match canonical_json_text(&envelope_value)
                .and_then(|text| {
                    verify_document(
                        DocumentFamily::Envelope,
                        &ENVELOPE_SET,
                        &text,
                        "failure envelope",
                    )?;
                    Ok(text)
                }) {
                Ok(text) => {
                    let digest = selection_digest(ENVELOPE_DOMAIN, text.as_bytes());
                    match paths
                        .run_handle
                        .create_file_verified(RUN_FILE_ENVELOPE, &paths.root, text.as_bytes())
                    {
                        Ok((path, identity)) => {
                            envelope_path = Some(path);
                            envelope_sha256 = Some(digest);
                            envelope_identity = Some(identity);
                        }
                        Err(write_error) => push_evidence_error(&mut evidence_error, &write_error),
                    }
                }
                Err(json_error) => push_evidence_error(&mut evidence_error, &json_error),
            }
        }

        let entry_value = failure_ledger_entry_json(
            paths,
            terminal_status,
            SelectionReceiptKind::for_terminal(terminal_status),
            stage,
            &error,
            &failure_reason,
            counters,
            partial_snapshot_sha256,
            receipt_sha256,
            ledger_document_sha256,
            finished_at,
        );
        let mut failure_ledger_entry: Option<String> = None;
        let mut failure_ledger_sha256: Option<[u8; 32]> = None;
        let mut failure_ledger_written = false;
        let mut failure_ledger_identity: Option<FileIdentity> = None;
        match canonical_json_text(&entry_value) {
            Ok(text) => {
                let digest = sha256_bytes(text.as_bytes());
                match paths.run_handle.create_file_verified(
                    RUN_FILE_FAILURE_LEDGER,
                    &paths.root,
                    format!("{text}\n").as_bytes(),
                ) {
                    Ok((_, identity)) => {
                        failure_ledger_entry = Some(text);
                        failure_ledger_sha256 = Some(digest);
                        failure_ledger_written = true;
                        failure_ledger_identity = Some(identity);
                    }
                    Err(write_error) => push_evidence_error(&mut evidence_error, &write_error),
                }
            }
            Err(json_error) => push_evidence_error(&mut evidence_error, &json_error),
        }

        // P0-E: the failure external event payload is written before the
        // publish and therefore before the marker. It binds no marker digest
        // and no event id.
        let failure_event_payload = event_payload_document(
            "FAILURE_TERMINAL",
            terminal_status,
            paths.token,
            state.source_seed,
            Some(paths.directory.as_path()),
            Some(stage),
            Some(&error),
            partial_snapshot_sha256,
            None,
            ledger_document_sha256,
            receipt_sha256,
            Some(failure_reason.as_str()),
            finished_at,
        );
        let mut event_payload_sha256: Option<[u8; 32]> = None;
        let mut event_payload_identity: Option<FileIdentity> = None;
        let mut failure_payload_text: Option<String> = None;
        match write_event_payload(paths, &failure_event_payload) {
            Ok((text, digest, identity)) => match read_verified_event_payload(paths, digest, &text) {
                Ok(persisted) => {
                    event_payload_sha256 = Some(digest);
                    event_payload_identity = Some(identity);
                    failure_payload_text = Some(persisted);
                }
                Err(verify_error) => push_evidence_error(&mut evidence_error, &verify_error),
            },
            Err(write_error) => push_evidence_error(&mut evidence_error, &write_error),
        }

        // Materialise the run directory only when every staged document that
        // could be written is durably in place; a publish is never overwritten
        // and each published document must still be the staged inode.
        let mut published_identities: Vec<(&str, FileIdentity)> = Vec::new();
        if let Some(identity) = partial_identity {
            published_identities.push((RUN_FILE_PARTIAL, identity));
        }
        if let Some(identity) = ledger_identity {
            published_identities.push((RUN_FILE_LEDGER, identity));
        }
        if let Some(identity) = receipt_identity {
            published_identities.push((RUN_FILE_RECEIPT, identity));
        }
        if let Some(identity) = envelope_identity {
            published_identities.push((RUN_FILE_ENVELOPE, identity));
        }
        if let Some(identity) = failure_ledger_identity {
            published_identities.push((RUN_FILE_FAILURE_LEDGER, identity));
        }
        if let Some(identity) = event_payload_identity {
            published_identities.push((RUN_FILE_EVENT_PAYLOAD, identity));
        }
        if let Err(publish_error) =
            paths
                .run_handle
                .publish_verified(
                    &paths.staging_parent_handle,
                    &paths.runs_handle,
                    &paths.directory,
                    &paths.root,
                    &published_identities,
                )
        {
            push_evidence_error(&mut evidence_error, &publish_error);
        }

        let partial_ok = !stage.retains_partial_snapshot() || partial_snapshot_path.is_some();
        let complete = evidence_error.is_none()
            && partial_ok
            && receipt_path.is_some()
            && ledger_written
            && failure_ledger_written
            && event_payload_sha256.is_some();
        // P0-B: the terminal marker is written immediately after the publish and
        // before any external event, so a failure log entry can never exist for
        // a run without an authoritative commit.
        let mut marker_written = false;
        let mut terminal_commit_sha256: Option<[u8; 32]> = None;
        if paths.is_published() {
            let commit = terminal_commit_document(
                paths.token,
                terminal_status.as_str(),
                complete,
                receipt_sha256,
                ledger_document_sha256,
                envelope_sha256,
                event_payload_sha256,
                finished_at,
            );
            // R35-07: the stored DAG is verified against the exact marker
            // before the marker is published; both lanes share one boundary.
            match commit_terminal_marker(paths, &commit) {
                Ok(digest) => {
                    marker_written = true;
                    terminal_commit_sha256 = Some(digest);
                }
                Err(commit_error) => push_evidence_error(&mut evidence_error, &commit_error),
            }
        }

        // P0-D: the external event is a projection of the committed marker. It
        // is appended once by event id; a deferred append never flips the
        // terminal result and recovery appends it exactly once.
        let mut external_terminal_entry: Option<String> = None;
        let mut external_log_status = SelectionExternalLogStatus::NotAttempted;
        if let Some(commit_digest) = terminal_commit_sha256 {
            let event_id = external_event_id(
                paths.token,
                &hex_digest(commit_digest),
                terminal_status.as_str(),
            );
            match failure_payload_text.as_deref() {
                Some(payload_text) => {
                    match external_event_line_from_payload(payload_text, commit_digest, &event_id) {
                        Ok(text) => {
                            let (status, append_error) =
                                append_external_event_once(&paths.evidence_root(), &text, &event_id);
                            external_log_status = status;
                            if matches!(
                                status,
                                SelectionExternalLogStatus::Appended
                                    | SelectionExternalLogStatus::AlreadyPresent
                            ) {
                                external_terminal_entry = Some(text);
                            }
                            if let Some(append_error) = append_error {
                                push_evidence_error(&mut evidence_error, &append_error);
                            }
                        }
                        Err(json_error) => push_evidence_error(&mut evidence_error, &json_error),
                    }
                }
                None => {
                    // ACD2 never rebuilds a missing payload from the marker. The
                    // durable payload is the only source for the external event;
                    // without it projection is deferred and the run stays
                    // recoverable.
                    external_log_status = SelectionExternalLogStatus::Deferred;
                    push_evidence_error(
                        &mut evidence_error,
                        &contract_violation_error(
                            "failure terminal has no persisted event payload; external projection is deferred",
                        ),
                    );
                }
            }
        }

        let published = paths.is_published();
        let run_directory = if published {
            paths.directory.clone()
        } else {
            paths.staging_directory.clone()
        };
        // Files are created under the staging directory before the publish
        // rename, so a staged path no longer exists once the run publishes.
        // Report the published sibling instead of a dead staging path.
        let keep = |path: Option<PathBuf>| {
            if !published {
                return None;
            }
            path.map(|staged| {
                paths
                    .directory
                    .join(staged.file_name().expect("staged evidence file name"))
            })
        };
        SelectionFailure {
            terminal_status,
            receipt_kind: SelectionReceiptKind::for_terminal(terminal_status),
            error,
            failed_at_stage: stage,
            counters: Some(counters),
            input_sha256: Some(state.input_sha256),
            config_sha256: Some(state.config_sha256),
            source_seed: state.source_seed,
            admission_token_sha256: paths.token,
            consumed_token: true,
            run_directory: Some(run_directory),
            partial_snapshot_path: keep(partial_snapshot_path),
            partial_snapshot_sha256,
            receipt_path: keep(receipt_path),
            receipt_sha256,
            metadata_path: keep(metadata_path),
            metadata_sha256,
            ledger_path: keep(if ledger_written {
                Some(paths.published.ledger.clone())
            } else {
                None
            }),
            ledger_payload_sha256: ledger_document_sha256,
            ledger_document_sha256,
            envelope_path: keep(envelope_path),
            envelope_sha256,
            failure_ledger_path: keep(if failure_ledger_written {
                Some(paths.published.failure_ledger.clone())
            } else {
                None
            }),
            failure_ledger_entry,
            failure_ledger_sha256,
            external_log_path: Some(paths.external.clone()),
            external_terminal_entry,
            external_log_status,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::Other,
            evidence_written: complete && marker_written,
            evidence_error,
            started_at: started_at.to_owned(),
            finished_at: finished_at.to_owned(),
        }
    }

    /// Remove the staged success documents of a run that must be aborted.
    ///
    /// Only files inside the private staging directory are removed, and only
    /// when the run directory was never published, so no historical evidence
    /// can ever be touched. This keeps the later failure `create_new` writes
    /// collision-free after a partial success.
    fn clear_staged_success_payload(paths: &SelectionRunPaths) -> Result<(), SearchError> {
        if paths.is_published() {
            return Err(contract_violation_error(format!(
                "refusing to clear success payload after run directory {} was published",
                paths.directory.display()
            )));
        }
        let mut removed = 0usize;
        let mut pending_error: Option<SearchError> = None;
        // P0-A: delete descriptor-relative through the pinned staging handle,
        // with the same symlink rejection and post-verify as file creation.
        for name in [
            RUN_FILE_METADATA,
            RUN_FILE_LEDGER,
            RUN_FILE_RECEIPT,
            RUN_FILE_ENVELOPE,
            RUN_FILE_EVENT_PAYLOAD,
        ] {
            match paths.run_handle.remove_file(name, &paths.root) {
                Ok(()) => removed += 1,
                Err(error) => {
                    if pending_error.is_none() {
                        pending_error = Some(error);
                    }
                }
            }
        }
        if removed > 0 {
            paths.run_handle.sync()?;
        }
        match pending_error {
            Some(error) => Err(error),
            None => Ok(()),
        }
    }

    fn failure_receipt_json(
        token: [u8; 32],
        terminal_status: SelectionTerminalStatus,
        failure_reason: &str,
        source_seed: [u8; 32],
        input_sha256: Option<[u8; 32]>,
        config_sha256: Option<[u8; 32]>,
        metadata_sha256: Option<[u8; 32]>,
        ledger_sha256: Option<[u8; 32]>,
        counters: &SelectionCounters,
        pair_cap: Option<u64>,
        pair_checks_reserved: u64,
        provenance: &SelectionProvenance,
        failure_detail: (SelectionStage, &SearchError, Option<[u8; 32]>),
        created_at: &str,
    ) -> Result<CanonicalJson, SearchError> {
        let (failed_at_stage, error, partial_sha) = failure_detail;
        // P0 FAILURE_LEDGER_RECEIPT_BINDING: a failure receipt is only ever
        // produced for a ledger that was actually persisted. A receipt without
        // a ledger digest would bind nothing and is fail-closed instead.
        let ledger_sha256 = ledger_sha256.ok_or_else(|| {
            contract_violation_error(
                "failure receipt requires the digest of the persisted failure ledger",
            )
        })?;
        let mut entries = vec![
            ("receipt_schema_version", json_text(SELECTION_RECEIPT_SCHEMA_VERSION)),
            (
                "receipt_kind",
                json_text(SelectionReceiptKind::for_terminal(terminal_status).as_str()),
            ),
            ("terminal_status", json_text(terminal_status.as_str())),
            ("failure_reason", json_text(failure_reason)),
            ("admission_token_sha256", json_hex(token)),
            ("binary_sha256", json_hex(provenance.binary_sha256)),
            ("source_closure_sha256", json_hex(provenance.source_closure_sha256)),
            (
                "feature_manifest_sha256",
                json_hex(provenance.feature_manifest_sha256),
            ),
            ("search_input_sha256", json_optional_hex(input_sha256)),
            ("source_seed", json_hex(source_seed)),
            ("config_sha256", json_optional_hex(config_sha256)),
            (
                "encoder_manifest_sha256",
                json_hex(provenance.encoder_manifest_sha256),
            ),
            ("coordinates_sha256", json_null()),
            ("metadata_sha256", json_optional_hex(metadata_sha256)),
            ("ledger_sha256", json_hex(ledger_sha256)),
            (
                "actual_counters",
                counters_object(counters, pair_cap, pair_checks_reserved),
            ),
            ("created_at", json_text(created_at)),
        ];
        entries.push(("failed_at_stage", json_text(failed_at_stage.as_str())));
        entries.push(("error_code", json_text(selection_error_code_name(error.code()))));
        entries.push(("error_message", json_text(error.detail())));
        entries.push(("partial_snapshot_sha256", json_optional_hex(partial_sha)));
        Ok(json_object(entries))
    }

    fn failure_ledger_json(
        token: [u8; 32],
        terminal_status: SelectionTerminalStatus,
        failure_reason: &str,
        source_seed: [u8; 32],
        input_sha256: Option<[u8; 32]>,
        config_sha256: Option<[u8; 32]>,
        metadata_sha256: Option<[u8; 32]>,
        _partial_snapshot_sha256: Option<[u8; 32]>,
        counters: &SelectionCounters,
        pair_cap: Option<u64>,
        pair_checks_reserved: u64,
        provenance: &SelectionProvenance,
        _failure_detail: (SelectionStage, &SearchError, Option<[u8; 32]>),
        created_at: &str,
    ) -> CanonicalJson {
        json_object(vec![
            ("schema", json_text(LEDGER_SCHEMA)),
            ("domain", json_text(LEDGER_DOMAIN)),
            ("coordinates_sha256", json_null()),
            ("metadata_sha256", json_optional_hex(metadata_sha256)),
            ("admission_token_sha256", json_hex(token)),
            ("binary_sha256", json_hex(provenance.binary_sha256)),
            ("source_closure_sha256", json_hex(provenance.source_closure_sha256)),
            (
                "feature_manifest_sha256",
                json_hex(provenance.feature_manifest_sha256),
            ),
            ("search_input_sha256", json_optional_hex(input_sha256)),
            ("source_seed", json_hex(source_seed)),
            ("config_sha256", json_optional_hex(config_sha256)),
            (
                "encoder_manifest_sha256",
                json_hex(provenance.encoder_manifest_sha256),
            ),
            (
                "actual_counters",
                counters_object(counters, pair_cap, pair_checks_reserved),
            ),
            ("terminal_status", json_text(terminal_status.as_str())),
            ("failure_reason", json_text(failure_reason)),
            ("created_at", json_text(created_at)),
        ])
    }
    fn record_admission_rejection(
        error: SearchError,
        admission_token_sha256: [u8; 32],
        evidence_root: &SelectionEvidenceRoot,
        timestamp: &str,
    ) -> SelectionFailure {
        let failure_reason = format!(
            "{}: {}",
            selection_error_code_name(error.code()),
            error.detail()
        );
        let event_value = json_object(vec![
            ("event", json_text("ADMISSION_REJECTED")),
            ("schema_id", json_text(SELECTION_EXTERNAL_LOG_SCHEMA_ID)),
            ("terminal_status", json_text("CONTRACT_VIOLATION")),
            ("receipt_kind", json_text("CONTRACT_VIOLATION_RECEIPT")),
            ("admission_token_sha256", json_hex(admission_token_sha256)),
            ("failure_reason", json_text(failure_reason.clone())),
            (
                "error_code",
                json_text(selection_error_code_name(error.code())),
            ),
            ("error_message", json_text(error.detail())),
            ("terminal_commit_sha256", json_null()),
            (
                "event_id",
                json_text(external_event_id(
                    admission_token_sha256,
                    "",
                    SelectionTerminalStatus::ContractViolation.as_str(),
                )),
            ),
            ("created_at", json_text(timestamp)),
        ]);
        let mut external_terminal_entry: Option<String> = None;
        let mut external_log_status = SelectionExternalLogStatus::NotAttempted;
        let mut evidence_error: Option<String> = None;
        match canonical_json_text(&event_value) {
            Ok(text) => {
                let event_id = external_event_id(
                    admission_token_sha256,
                    "",
                    SelectionTerminalStatus::ContractViolation.as_str(),
                );
                match append_external_event_once(evidence_root, &text, &event_id) {
                    (status @ (SelectionExternalLogStatus::Appended
                    | SelectionExternalLogStatus::AlreadyPresent), None) => {
                        external_log_status = status;
                        external_terminal_entry = Some(text);
                    }
                    (status, error) => {
                        external_log_status = status;
                        if let Some(write_error) = error {
                            push_evidence_error(&mut evidence_error, &write_error);
                        }
                    }
                }
            }
            Err(json_error) => push_evidence_error(&mut evidence_error, &json_error),
        }
        let evidence_written = external_terminal_entry.is_some() && evidence_error.is_none();
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error,
            failed_at_stage: SelectionStage::AdmissionToken,
            counters: None,
            input_sha256: None,
            config_sha256: None,
            source_seed: [0u8; 32],
            admission_token_sha256,
            consumed_token: false,
            run_directory: None,
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry,
            external_log_status,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::Other,
            evidence_written,
            evidence_error,
            started_at: timestamp.to_owned(),
            finished_at: timestamp.to_owned(),
        }
    }

    fn record_initialisation_failure(
        error: SearchError,
        evidence_root: &SelectionEvidenceRoot,
        admission_token_sha256: [u8; 32],
        input_sha256: [u8; 32],
        config_sha256: [u8; 32],
        source_seed: [u8; 32],
        consumed_token: bool,
        claim_published: bool,
        started_at: &str,
        finished_at: &str,
    ) -> SelectionFailure {
        let mut external_terminal_entry: Option<String> = None;
        let mut external_log_status = SelectionExternalLogStatus::NotAttempted;
        let mut evidence_error: Option<String> = None;
        // A failure that happened before any durable claim existed must not
        // project an external terminal event: doing so would turn an
        // uninitialised token into a claimed one in the failure log. Only a
        // published claim (and the staging failures that can follow it) may
        // append `EVIDENCE_CONFLICT`.
        if claim_published {
            let failure_reason = format!(
                "{}: {}",
                selection_error_code_name(error.code()),
                error.detail()
            );
            let event_value = json_object(vec![
                ("event", json_text("EVIDENCE_CONFLICT")),
                ("schema_id", json_text(SELECTION_EXTERNAL_LOG_SCHEMA_ID)),
                ("terminal_status", json_text("CONTRACT_VIOLATION")),
                ("receipt_kind", json_text("CONTRACT_VIOLATION_RECEIPT")),
                ("admission_token_sha256", json_hex(admission_token_sha256)),
                ("search_input_sha256", json_hex(input_sha256)),
                ("config_sha256", json_hex(config_sha256)),
                ("failure_reason", json_text(failure_reason)),
                (
                    "error_code",
                    json_text(selection_error_code_name(error.code())),
                ),
                ("error_message", json_text(error.detail())),
                ("terminal_commit_sha256", json_null()),
                (
                    "event_id",
                    json_text(external_event_id(
                        admission_token_sha256,
                        "",
                        SelectionTerminalStatus::ContractViolation.as_str(),
                    )),
                ),
                ("created_at", json_text(started_at)),
            ]);
            match canonical_json_text(&event_value) {
                Ok(text) => {
                    let event_id = external_event_id(
                        admission_token_sha256,
                        "",
                        SelectionTerminalStatus::ContractViolation.as_str(),
                    );
                    match append_external_event_once(evidence_root, &text, &event_id) {
                        (status @ (SelectionExternalLogStatus::Appended
                        | SelectionExternalLogStatus::AlreadyPresent), None) => {
                            external_log_status = status;
                            external_terminal_entry = Some(text);
                        }
                        (status, error) => {
                            external_log_status = status;
                            if let Some(write_error) = error {
                                push_evidence_error(&mut evidence_error, &write_error);
                            }
                        }
                    }
                }
                Err(json_error) => push_evidence_error(&mut evidence_error, &json_error),
            }
        }
        let evidence_written = external_terminal_entry.is_some() && evidence_error.is_none();
        SelectionFailure {
            terminal_status: SelectionTerminalStatus::ContractViolation,
            receipt_kind: SelectionReceiptKind::ContractViolation,
            error,
            failed_at_stage: SelectionStage::EvidenceInitialisation,
            counters: Some(SelectionCounters::default()),
            input_sha256: Some(input_sha256),
            config_sha256: Some(config_sha256),
            source_seed,
            admission_token_sha256,
            consumed_token,
            run_directory: None,
            partial_snapshot_path: None,
            partial_snapshot_sha256: None,
            receipt_path: None,
            receipt_sha256: None,
            metadata_path: None,
            metadata_sha256: None,
            ledger_path: None,
            ledger_payload_sha256: None,
            ledger_document_sha256: None,
            envelope_path: None,
            envelope_sha256: None,
            failure_ledger_path: None,
            failure_ledger_entry: None,
            failure_ledger_sha256: None,
            external_log_path: Some(evidence_root.external_log_path()),
            external_terminal_entry,
            external_log_status,
            lock_outcome: None,
            failure_kind: SelectionFailureKind::Other,
            evidence_written,
            evidence_error,
            started_at: started_at.to_owned(),
            finished_at: finished_at.to_owned(),
        }
    }

    fn success_aborted_failure(
        paths: &mut SelectionRunPaths,
        success: &SelectionSuccess,
        error: SearchError,
        provenance: &SelectionProvenance,
        started_at: &str,
        finished_at: &str,
    ) -> SelectionFailure {
        // A success whose terminal evidence is not durable is reported as
        // ABORTED at EvidencePersist and never as a success-shaped result.
        //
        // The success documents and the failure documents are the same file
        // names, so a staged, uncommitted success payload must be removed before
        // the failure lifecycle writes its own `create_new` documents. Only the
        // private staging directory of this very run is touched; a published run
        // directory is never modified.
        let mut abort_error = error;
        if !paths.is_published() {
            if let Err(clear_error) = clear_staged_success_payload(paths) {
                abort_error = SearchError::new(
                    abort_error.code(),
                    format!(
                        "{}; staged success payload could not be cleared: {}",
                        abort_error.detail(),
                        clear_error.detail()
                    ),
                );
            }
        }
        failure_from_stop(
            paths,
            SelectionRunStop {
                terminal_status: SelectionTerminalStatus::Aborted,
                stage: SelectionStage::EvidencePersist,
                error: abort_error,
                state: SelectionRunState::from_success(success),
            },
            provenance,
            started_at,
            finished_at,
        )
    }

    fn canonical_text_or_error(value: &CanonicalJson, label: &str) -> Result<String, SearchError> {
        canonical_json_text(value).map_err(|detail| {
            SearchError::new(
                SearchErrorCode::InternalInvariant,
                format!("selection {label} canonical json failed: {detail}"),
            )
        })
    }

    fn push_evidence_error(slot: &mut Option<String>, error: &SearchError) {
        let message = format!(
            "{}: {}",
            selection_error_code_name(error.code()),
            error.detail()
        );
        push_text_evidence_error(slot, &message);
    }

    fn push_text_evidence_error(slot: &mut Option<String>, message: &str) {
        match slot {
            Some(existing) => {
                existing.push_str(" | ");
                existing.push_str(message);
            }
            None => *slot = Some(message.to_owned()),
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn failure_ledger_entry_json(
        paths: &SelectionRunPaths,
        terminal_status: SelectionTerminalStatus,
        receipt_kind: SelectionReceiptKind,
        stage: SelectionStage,
        error: &SearchError,
        failure_reason: &str,
        counters: SelectionCounters,
        partial_snapshot_sha256: Option<[u8; 32]>,
        receipt_sha256: Option<[u8; 32]>,
        ledger_payload_sha256: Option<[u8; 32]>,
        created_at: &str,
    ) -> CanonicalJson {
        json_object(vec![
            (
                "failure_ledger_schema_version",
                json_text(SELECTION_FAILURE_LEDGER_SCHEMA_ID),
            ),
            ("entry_kind", json_text("FAILURE")),
            ("terminal_status", json_text(terminal_status.as_str())),
            ("receipt_kind", json_text(receipt_kind.as_str())),
            ("admission_token_sha256", json_hex(paths.token)),
            ("run_directory", json_text(path_text(&paths.directory))),
            (
                "partial_snapshot_path",
                json_text(path_text(&paths.published.partial)),
            ),
            (
                "partial_snapshot_sha256",
                json_optional_hex(partial_snapshot_sha256),
            ),
            ("receipt_path", json_text(path_text(&paths.published.receipt))),
            ("receipt_sha256", json_optional_hex(receipt_sha256)),
            ("ledger_path", json_text(path_text(&paths.published.ledger))),
            (
                "ledger_payload_sha256",
                json_optional_hex(ledger_payload_sha256),
            ),
            ("failed_at_stage", json_text(stage.as_str())),
            (
                "error_code",
                json_text(selection_error_code_name(error.code())),
            ),
            ("error_message", json_text(error.detail())),
            ("failure_reason", json_text(failure_reason)),
            ("actual_counters", counters_json(&counters)),
            ("created_at", json_text(created_at)),
        ])
    }

    #[allow(clippy::too_many_arguments)]
    fn external_event_json(
        event: &str,
        terminal_status: SelectionTerminalStatus,
        admission_token_sha256: [u8; 32],
        source_seed: [u8; 32],
        run_directory: Option<&Path>,
        stage: Option<SelectionStage>,
        error: Option<&SearchError>,
        partial_snapshot_sha256: Option<[u8; 32]>,
        ledger_payload_sha256: Option<[u8; 32]>,
        ledger_document_sha256: Option<[u8; 32]>,
        receipt_sha256: Option<[u8; 32]>,
        failure_reason: Option<&str>,
        terminal_commit_sha256: Option<[u8; 32]>,
        event_id: &str,
        created_at: &str,
    ) -> CanonicalJson {
        let mut entries: Vec<(&'static str, CanonicalJson)> = vec![
            ("event", json_text(event)),
            ("schema_id", json_text(SELECTION_EXTERNAL_LOG_SCHEMA_ID)),
            ("terminal_status", json_text(terminal_status.as_str())),
            ("admission_token_sha256", json_hex(admission_token_sha256)),
            ("source_seed", json_hex(source_seed)),
            (
                "run_directory",
                run_directory.map_or_else(json_null, |path| json_text(path_text(path))),
            ),
            (
                "failed_at_stage",
                stage.map_or_else(json_null, |value| json_text(value.as_str())),
            ),
            (
                "error_code",
                error.map_or_else(json_null, |value| {
                    json_text(selection_error_code_name(value.code()))
                }),
            ),
            (
                "error_message",
                error.map_or_else(json_null, |value| json_text(value.detail())),
            ),
            (
                "partial_snapshot_sha256",
                json_optional_hex(partial_snapshot_sha256),
            ),
            (
                "ledger_payload_sha256",
                json_optional_hex(ledger_payload_sha256),
            ),
            (
                "ledger_document_sha256",
                json_optional_hex(ledger_document_sha256),
            ),
            ("receipt_sha256", json_optional_hex(receipt_sha256)),
            (
                "terminal_commit_sha256",
                json_optional_hex(terminal_commit_sha256),
            ),
            (
                "failure_reason",
                failure_reason.map_or_else(json_null, |text| json_text(text)),
            ),
            ("event_id", json_text(event_id)),
            ("created_at", json_text(created_at)),
        ];
        json_object(entries)
    }

    #[allow(clippy::too_many_arguments)]
    fn started_event(
        paths: &SelectionRunPaths,
        admission_token_sha256: [u8; 32],
        input_sha256: [u8; 32],
        config_sha256: [u8; 32],
        source_seed: [u8; 32],
        provenance: &SelectionProvenance,
        created_at: &str,
    ) -> Result<String, SearchError> {
        let value = json_object(vec![
            ("event", json_text("STARTED")),
            ("schema_id", json_text(SELECTION_EXTERNAL_LOG_SCHEMA_ID)),
            ("terminal_status", json_null()),
            ("admission_token_sha256", json_hex(admission_token_sha256)),
            ("run_directory", json_text(path_text(&paths.directory))),
            ("source_seed", json_hex(source_seed)),
            ("search_input_sha256", json_hex(input_sha256)),
            ("config_sha256", json_hex(config_sha256)),
            ("binary_sha256", json_hex(provenance.binary_sha256)),
            (
                "source_closure_sha256",
                json_hex(provenance.source_closure_sha256),
            ),
            (
                "feature_manifest_sha256",
                json_hex(provenance.feature_manifest_sha256),
            ),
            (
                "encoder_manifest_sha256",
                json_hex(provenance.encoder_manifest_sha256),
            ),
            ("terminal_commit_sha256", json_null()),
            (
                "event_id",
                json_text(external_event_id(admission_token_sha256, "", "STARTED")),
            ),
            ("created_at", json_text(created_at)),
        ]);
        canonical_json_text(&value).map_err(|detail| {
            SearchError::new(
                SearchErrorCode::InternalInvariant,
                format!("selection started event canonical json failed: {detail}"),
            )
        })
    }

    fn counters_json(counters: &SelectionCounters) -> CanonicalJson {
        json_object(vec![
            (
                "coarse_candidates_scored",
                json_int(counters.coarse_candidates_scored),
            ),
            (
                "coarse_ligand_atom_ops",
                json_int(counters.coarse_ligand_atom_ops),
            ),
            (
                "coarse_receptor_overlap_checks",
                json_int(counters.coarse_receptor_overlap_checks),
            ),
            (
                "detailed_candidates_scored",
                json_int(counters.detailed_candidates_scored),
            ),
            (
                "detailed_atom_pair_checks",
                json_int(counters.detailed_atom_pair_checks),
            ),
            (
                "placement_pair_checks",
                json_int(counters.placement_pair_checks),
            ),
            ("placement_attempts", json_int(counters.placement_attempts)),
            (
                "placement_transforms",
                json_int(counters.placement_transforms),
            ),
            (
                "placement_successes",
                json_int(counters.placement_successes),
            ),
            ("placement_failures", json_int(counters.placement_failures)),
            (
                "selector_pair_checks_total",
                json_int(counters.selector_pair_checks_total),
            ),
        ])
    }

    fn counters_values(counters: &SelectionCounters) -> [u64; 11] {
        [
            counters.coarse_candidates_scored,
            counters.coarse_ligand_atom_ops,
            counters.coarse_receptor_overlap_checks,
            counters.detailed_candidates_scored,
            counters.detailed_atom_pair_checks,
            counters.placement_pair_checks,
            counters.placement_attempts,
            counters.placement_transforms,
            counters.placement_successes,
            counters.placement_failures,
            counters.selector_pair_checks_total,
        ]
    }

    fn path_text(path: &Path) -> String {
        path.to_string_lossy().into_owned()
    }

    /// Bounds-checked cursor over the writer's variable-length partial
    /// snapshot layout. `partial_snapshot_bytes` is the reference encoder, so
    /// the verifier reads exactly the fields it writes, in order, and rejects
    /// a buffer that does not end exactly where the final timestamp ends.
    struct PartialSnapshotCursor<'a> {
        bytes: &'a [u8],
        offset: usize,
    }

    impl<'a> PartialSnapshotCursor<'a> {
        fn new(bytes: &'a [u8]) -> Self {
            Self { bytes, offset: 0 }
        }

        fn take(&mut self, len: usize, what: &str) -> Result<&'a [u8], SearchError> {
            let end = self.offset.checked_add(len).ok_or_else(|| {
                contract_violation_error(format!(
                    "partial snapshot length overflows while reading {what}"
                ))
            })?;
            if end > self.bytes.len() {
                return Err(contract_violation_error(format!(
                    "partial snapshot is truncated while reading {what}"
                )));
            }
            let slice = &self.bytes[self.offset..end];
            self.offset = end;
            Ok(slice)
        }

        fn u8(&mut self, what: &str) -> Result<u8, SearchError> {
            Ok(self.take(1, what)?[0])
        }

        fn u32(&mut self, what: &str) -> Result<u32, SearchError> {
            let bytes = self.take(4, what)?;
            Ok(u32::from_be_bytes([
                bytes[0], bytes[1], bytes[2], bytes[3],
            ]))
        }

        fn u64(&mut self, what: &str) -> Result<u64, SearchError> {
            let bytes = self.take(8, what)?;
            let mut value = [0u8; 8];
            value.copy_from_slice(bytes);
            Ok(u64::from_be_bytes(value))
        }

        fn f64(&mut self, what: &str) -> Result<f64, SearchError> {
            Ok(f64::from_bits(self.u64(what)?))
        }

        fn length(&mut self, what: &str) -> Result<usize, SearchError> {
            let value = self.u64(what)?;
            usize::try_from(value).map_err(|_| {
                contract_violation_error(format!(
                    "partial snapshot {what} length {value} does not fit in memory"
                ))
            })
        }

        fn text(&mut self, what: &str) -> Result<&'a str, SearchError> {
            let length = self.length(what)?;
            let bytes = self.take(length, what)?;
            std::str::from_utf8(bytes).map_err(|error| {
                contract_violation_error(format!("partial snapshot {what} is not utf-8: {error}"))
            })
        }
    }

    fn partial_status_tag(status: &str) -> Option<u32> {
        Some(match status {
            "SUCCESS" => 1,
            "FAILURE" => 2,
            "CONTRACT_VIOLATION" => 3,
            "ABORTED" => 4,
            _ => return None,
        })
    }

    fn partial_stage_from_tag(tag: u32) -> Option<SelectionStage> {
        Some(match tag {
            1 => SelectionStage::AdmissionToken,
            2 => SelectionStage::EvidenceInitialisation,
            3 => SelectionStage::PairCapAdmission,
            4 => SelectionStage::ConfigurationValidation,
            5 => SelectionStage::InputValidation,
            6 => SelectionStage::Preflight,
            7 => SelectionStage::Placement,
            8 => SelectionStage::CoarseSelection,
            9 => SelectionStage::DetailedSelection,
            10 => SelectionStage::CounterValidation,
            11 => SelectionStage::CapValidation,
            12 => SelectionStage::SnapshotAssembly,
            13 => SelectionStage::ReceiptSeal,
            14 => SelectionStage::EvidencePersist,
            _ => return None,
        })
    }

    fn verify_partial_snapshot(
        bytes: &[u8],
        token: [u8; 32],
        status: &str,
        source_seed: [u8; 32],
        search_input_sha256: Option<[u8; 32]>,
        config_sha256: Option<[u8; 32]>,
        expected_stage: Option<&str>,
    ) -> Result<(), SearchError> {
        if status == TERMINAL_STATUS_SUCCESS {
            return Err(contract_violation_error(
                "a SUCCESS terminal commit cannot bind a partial snapshot",
            ));
        }
        let expected_status = partial_status_tag(status).ok_or_else(|| {
            contract_violation_error(format!(
                "partial snapshot status {status:?} is not a terminal failure status"
            ))
        })?;
        if bytes.len() < PARTIAL_SNAPSHOT_HEADER_LEN {
            return Err(contract_violation_error(format!(
                "partial snapshot length {} is smaller than the {PARTIAL_SNAPSHOT_HEADER_LEN}-byte header",
                bytes.len()
            )));
        }
        let mut cursor = PartialSnapshotCursor::new(bytes);
        if cursor.take(PARTIAL_SNAPSHOT_MAGIC.len(), "magic")? != PARTIAL_SNAPSHOT_MAGIC {
            return Err(contract_violation_error("partial snapshot magic mismatch"));
        }
        let version = cursor.u32("version")?;
        if version != PARTIAL_SNAPSHOT_VERSION {
            return Err(contract_violation_error(format!(
                "partial snapshot version {version} is not {PARTIAL_SNAPSHOT_VERSION}"
            )));
        }
        let status_tag = cursor.u32("terminal status")?;
        if status_tag != expected_status {
            return Err(contract_violation_error(format!(
                "partial snapshot status tag {status_tag} does not match {status}"
            )));
        }
        let stage_tag = cursor.u32("stage")?;
        let stage = partial_stage_from_tag(stage_tag).ok_or_else(|| {
            contract_violation_error(format!(
                "partial snapshot stage tag {stage_tag} is not a selection stage"
            ))
        })?;
        if let Some(expected) = expected_stage {
            if stage.as_str() != expected {
                return Err(contract_violation_error(format!(
                    "partial snapshot stage {} does not match the failure receipt failed_at_stage {expected}",
                    stage.as_str()
                )));
            }
        }
        if !stage.retains_partial_snapshot() {
            return Err(contract_violation_error(format!(
                "partial snapshot stage {} cannot retain a partial snapshot",
                stage.as_str()
            )));
        }
        let selection_only = cursor.u8("selection_only")?;
        let stop_before_refinement = cursor.u8("stop_before_refinement")?;
        let success_input = cursor.u8("success_input")?;
        if selection_only != 1 || stop_before_refinement != 1 || success_input != 0 {
            return Err(contract_violation_error(
                "partial snapshot header flags are not the failure-only contract",
            ));
        }
        if cursor.take(32, "admission token")? != &token[..] {
            return Err(contract_violation_error(
                "partial snapshot token does not match the terminal commit",
            ));
        }
        if cursor.take(32, "source seed")? != &source_seed[..] {
            return Err(contract_violation_error(
                "partial snapshot source seed does not match the terminal commit",
            ));
        }
        let snapshot_input = cursor.take(32, "input digest")?;
        if let Some(expected) = search_input_sha256 {
            if snapshot_input != &expected[..] {
                return Err(contract_violation_error(
                    "partial snapshot input digest does not match the terminal commit",
                ));
            }
        }
        let snapshot_config = cursor.take(32, "config digest")?;
        if let Some(expected) = config_sha256 {
            if snapshot_config != &expected[..] {
                return Err(contract_violation_error(
                    "partial snapshot config digest does not match the terminal commit",
                ));
            }
        }
        let flags = cursor.u8("flags")?;
        if flags & !0b1_1111 != 0 {
            return Err(contract_violation_error(format!(
                "partial snapshot flags {flags:#010b} contain unknown bits"
            )));
        }
        if flags & 1 == 0 {
            return Err(contract_violation_error(
                "partial snapshot must carry its counters",
            ));
        }
        for _ in 0..PARTIAL_SNAPSHOT_COUNTER_COUNT {
            cursor.u64("counter")?;
        }
        let slot_count = cursor.u64("slot count")?;
        if slot_count > SELECTION_SLOT_COUNT as u64 {
            return Err(contract_violation_error(format!(
                "partial snapshot slot count {slot_count} exceeds {SELECTION_SLOT_COUNT}"
            )));
        }
        // The writer records slots after placement. A failure after placement
        // therefore always carries the full selection; only a placement-stage
        // failure may stop with fewer (including zero) slots.
        if !matches!(stage, SelectionStage::Placement) && slot_count != SELECTION_SLOT_COUNT as u64 {
            return Err(contract_violation_error(format!(
                "partial snapshot at stage {} stores {slot_count} slots instead of {SELECTION_SLOT_COUNT}",
                stage.as_str()
            )));
        }
        for index in 0..slot_count {
            let slot_index = cursor.u64("slot index")?;
            if slot_index != index {
                return Err(contract_violation_error(format!(
                    "partial snapshot slot {index} stores index {slot_index}"
                )));
            }
            cursor.u32("orientation index")?;
            cursor.u32("primary surface")?;
            cursor.u32("primary anchor")?;
            let secondary = cursor.u8("secondary key flag")?;
            if secondary > 1 {
                return Err(contract_violation_error(format!(
                    "partial snapshot slot {index} has secondary key flag {secondary}"
                )));
            }
            cursor.u32("secondary surface")?;
            cursor.u32("secondary anchor")?;
            cursor.u8("placement mode")?;
            cursor.f64("anchor fit rmsd")?;
            cursor.f64("coarse score")?;
            cursor.f64("detailed score")?;
            let gap = cursor.u8("gap flag")?;
            if gap > 1 {
                return Err(contract_violation_error(format!(
                    "partial snapshot slot {index} has gap flag {gap}"
                )));
            }
            if gap == 1 {
                cursor.f64("minimum receptor gap")?;
            }
            let coordinates = cursor.length("coordinate count")?;
            for _ in 0..coordinates {
                cursor.f64("coordinate x")?;
                cursor.f64("coordinate y")?;
                cursor.f64("coordinate z")?;
            }
        }
        let coarse_count = cursor.length("coarse index count")?;
        if coarse_count > SELECTION_SLOT_COUNT {
            return Err(contract_violation_error(format!(
                "partial snapshot coarse index count {coarse_count} exceeds {SELECTION_SLOT_COUNT}"
            )));
        }
        for _ in 0..coarse_count {
            let index = cursor.u32("coarse index")?;
            if index as usize >= SELECTION_SLOT_COUNT {
                return Err(contract_violation_error(format!(
                    "partial snapshot coarse index {index} is outside the selection"
                )));
            }
        }
        let refinement_count = cursor.length("refinement index count")?;
        if refinement_count > SELECTION_SLOT_COUNT {
            return Err(contract_violation_error(format!(
                "partial snapshot refinement index count {refinement_count} exceeds {SELECTION_SLOT_COUNT}"
            )));
        }
        for _ in 0..refinement_count {
            let index = cursor.u32("refinement index")?;
            if index as usize >= SELECTION_SLOT_COUNT {
                return Err(contract_violation_error(format!(
                    "partial snapshot refinement index {index} is outside the selection"
                )));
            }
        }
        cursor.text("started_at")?;
        cursor.text("finished_at")?;
        if cursor.offset != bytes.len() {
            return Err(contract_violation_error(format!(
                "partial snapshot has {} trailing bytes",
                bytes.len() - cursor.offset
            )));
        }
        Ok(())
    }

    fn partial_snapshot_bytes(
        admission_token_sha256: [u8; 32],
        terminal_status: SelectionTerminalStatus,
        stage: SelectionStage,
        state: &SelectionRunState,
        started_at: &str,
        finished_at: &str,
    ) -> Vec<u8> {
        let mut bytes = Vec::new();
        bytes.extend_from_slice(PARTIAL_SNAPSHOT_MAGIC);
        bytes.extend_from_slice(&PARTIAL_SNAPSHOT_VERSION.to_be_bytes());
        bytes.extend_from_slice(&terminal_status.tag().to_be_bytes());
        bytes.extend_from_slice(&stage.tag().to_be_bytes());
        bytes.push(1); // selection_only
        bytes.push(1); // stop_before_refinement
        bytes.push(0); // success_input: a partial snapshot is never success evidence
        bytes.extend_from_slice(&admission_token_sha256);
        bytes.extend_from_slice(&state.source_seed);
        bytes.extend_from_slice(&state.input_sha256);
        bytes.extend_from_slice(&state.config_sha256);
        let mut flags = 1u8; // counters present
        if state.placement_completed {
            flags |= 1 << 1;
        }
        if state.coarse_completed {
            flags |= 1 << 2;
        }
        if state.detailed_completed {
            flags |= 1 << 3;
        }
        if state.counters_sealed {
            flags |= 1 << 4;
        }
        bytes.push(flags);
        for value in counters_values(&state.counters) {
            bytes.extend_from_slice(&value.to_be_bytes());
        }
        bytes.extend_from_slice(&(state.slots.len() as u64).to_be_bytes());
        for slot in &state.slots {
            bytes.extend_from_slice(&(slot.slot_index as u64).to_be_bytes());
            bytes.extend_from_slice(&slot.key.orientation_index.to_be_bytes());
            bytes.extend_from_slice(&slot.key.primary_surface_id.0.to_be_bytes());
            bytes.extend_from_slice(&slot.key.primary_ligand_anchor_id.0.to_be_bytes());
            match (
                slot.key.secondary_surface_id,
                slot.key.secondary_ligand_anchor_id,
            ) {
                (Some(surface), Some(anchor)) => {
                    bytes.push(1);
                    bytes.extend_from_slice(&surface.0.to_be_bytes());
                    bytes.extend_from_slice(&anchor.0.to_be_bytes());
                }
                _ => {
                    bytes.push(0);
                    bytes.extend_from_slice(&0u32.to_be_bytes());
                    bytes.extend_from_slice(&0u32.to_be_bytes());
                }
            }
            bytes.push(slot.placement_mode as u8);
            bytes.extend_from_slice(&slot.anchor_fit_rmsd_angstrom.to_bits().to_be_bytes());
            bytes.extend_from_slice(&slot.coarse_score.to_bits().to_be_bytes());
            bytes.extend_from_slice(&slot.detailed_score.to_bits().to_be_bytes());
            match slot.minimum_receptor_gap_angstrom {
                Some(gap) => {
                    bytes.push(1);
                    bytes.extend_from_slice(&gap.to_bits().to_be_bytes());
                }
                None => {
                    bytes.push(0);
                }
            }
            bytes.extend_from_slice(&(slot.coordinates.len() as u64).to_be_bytes());
            for position in &slot.coordinates {
                for value in [position.x, position.y, position.z] {
                    bytes.extend_from_slice(&value.to_bits().to_be_bytes());
                }
            }
        }
        bytes.extend_from_slice(&(state.coarse_indices.len() as u64).to_be_bytes());
        for index in &state.coarse_indices {
            bytes.extend_from_slice(&(*index as u32).to_be_bytes());
        }
        bytes.extend_from_slice(&(state.refinement_indices.len() as u64).to_be_bytes());
        for index in &state.refinement_indices {
            bytes.extend_from_slice(&(*index as u32).to_be_bytes());
        }
        for timestamp in [started_at, finished_at] {
            let raw = timestamp.as_bytes();
            bytes.extend_from_slice(&(raw.len() as u64).to_be_bytes());
            bytes.extend_from_slice(raw);
        }
        bytes
    }

    fn reject_forbidden_selection_config(config: &SearchConfig) -> Result<(), SearchError> {
        if config.refinement_policy != crate::model::RefinementPolicy::LegacyUnconditional {
            return invalid_config(
                "selection API rejects refinement_policy; no refinement policy may enter the selection pass",
            );
        }
        if config.export_energy_terms {
            return invalid_config("selection API rejects export_energy_terms");
        }
        if config.surface_clearance_recheck {
            return invalid_config("selection API rejects surface_clearance_recheck");
        }
        if config.anchor_radius_clearance {
            return invalid_config("selection API rejects anchor_radius_clearance");
        }
        if config.per_sample_target_geometry {
            return invalid_config("selection API rejects per_sample_target_geometry");
        }
        Ok(())
    }

    fn validate_selection_counters(
        counters: &SelectionCounters,
        input: &SearchInput,
    ) -> Result<(), SearchError> {
        let slots = SELECTION_SLOT_COUNT as u64;
        let ligand = input.ligand_atoms.len() as u64;
        let receptor = input.receptor_atoms.len() as u64;
        let expected_coarse_atom_ops = checked_mul(
            slots,
            checked_mul(2, ligand, "coarse atom ops")?,
            "coarse atom ops",
        )?;
        let expected_coarse_receptor = checked_mul(slots, receptor, "coarse receptor checks")?;
        let expected_detailed_pairs = checked_mul(
            slots,
            checked_mul(ligand, receptor, "detailed pair checks")?,
            "detailed pair checks",
        )?;
        for (label, actual, expected) in [
            (
                "coarse_candidates_scored",
                counters.coarse_candidates_scored,
                slots,
            ),
            (
                "coarse_ligand_atom_ops",
                counters.coarse_ligand_atom_ops,
                expected_coarse_atom_ops,
            ),
            (
                "coarse_receptor_overlap_checks",
                counters.coarse_receptor_overlap_checks,
                expected_coarse_receptor,
            ),
            (
                "detailed_candidates_scored",
                counters.detailed_candidates_scored,
                slots,
            ),
            (
                "detailed_atom_pair_checks",
                counters.detailed_atom_pair_checks,
                expected_detailed_pairs,
            ),
            ("placement_pair_checks", counters.placement_pair_checks, 0),
            ("placement_attempts", counters.placement_attempts, slots),
            ("placement_transforms", counters.placement_transforms, slots),
            ("placement_successes", counters.placement_successes, slots),
            ("placement_failures", counters.placement_failures, 0),
        ] {
            if actual != expected {
                return contract_violation(format!(
                    "selection counter {label} observed {actual} but contract requires {expected}"
                ));
            }
        }
        let expected_total = counters
            .coarse_receptor_overlap_checks
            .checked_add(counters.detailed_atom_pair_checks)
            .ok_or_else(|| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "selection selector total overflowed",
                )
            })?;
        if counters.selector_pair_checks_total != expected_total {
            return contract_violation("selector_pair_checks_total is not the observed sum");
        }
        Ok(())
    }

    fn checked_mul(left: u64, right: u64, label: &str) -> Result<u64, SearchError> {
        left.checked_mul(right).ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                format!("selection {label} overflowed"),
            )
        })
    }

    /// Build the frozen snapshot rows in original slot order while preserving
    /// the native selection order in `coarse_indices`.
    ///
    /// The R2 v3 contract requires `rows[i].slot_index == i` and
    /// `coarse_indices`/`refinement_indices` to stay in selection order. The
    /// previous implementation equated the two orders and rejected valid
    /// selections whose first coarse candidate was not slot zero.
    /// Map native selection positions to allocation slots and require the
    /// 64-slot permutation invariant. `candidates[index].slot_index` is the
    /// producer/consumer boundary: selection indices address the compacted
    /// candidate vector, while slots address the fixed 64-slot snapshot.
    fn selection_slots(
        candidates: &[crate::surface::Candidate],
        indices: &[usize],
        label: &str,
    ) -> Result<Vec<usize>, SearchError> {
        if indices.len() != SELECTION_SLOT_COUNT {
            return contract_violation(format!(
                "{label} indices length is {} where {SELECTION_SLOT_COUNT} are required",
                indices.len()
            ));
        }
        let mut slots = Vec::with_capacity(SELECTION_SLOT_COUNT);
        for (position, &index) in indices.iter().enumerate() {
            let Some(candidate) = candidates.get(index) else {
                return contract_violation(format!(
                    "{label} index {index} at position {position} is out of range for {} candidates",
                    candidates.len()
                ));
            };
            slots.push(candidate.slot_index);
        }
        require_complete_permutation(&slots, &format!("{label} slots"))?;
        Ok(slots)
    }

    fn selection_rows_in_slot_order(
        candidates: &[crate::surface::Candidate],
        coarse_indices: &[usize],
    ) -> Result<(Vec<SelectionRow>, Vec<f64>, Vec<f64>), SearchError> {
        require_complete_permutation(coarse_indices, "coarse indices")?;
        let mut rows: Vec<Option<SelectionRow>> =
            (0..SELECTION_SLOT_COUNT).map(|_| None).collect();
        let mut coarse_scores = Vec::with_capacity(SELECTION_SLOT_COUNT);
        let mut detailed_scores = Vec::with_capacity(SELECTION_SLOT_COUNT);
        let mut slots_seen = vec![false; SELECTION_SLOT_COUNT];
        for &candidate_index in coarse_indices {
            let Some(candidate) = candidates.get(candidate_index) else {
                return contract_violation(format!(
                    "coarse index {candidate_index} is out of range for {} candidates",
                    candidates.len()
                ));
            };
            let slot = candidate.slot_index;
            if slot >= SELECTION_SLOT_COUNT {
                return contract_violation(format!(
                    "coarse index {candidate_index} resolves out-of-range slot {slot}"
                ));
            }
            if slots_seen[slot] {
                return contract_violation(format!(
                    "coarse index {candidate_index} resolves slot {slot} more than once"
                ));
            }
            slots_seen[slot] = true;
            if candidate.coordinates_angstrom.len() != SELECTION_PINNED_LIGAND_ATOMS {
                return contract_violation(format!(
                    "selection slot {slot} carries {} coordinates where {SELECTION_PINNED_LIGAND_ATOMS} are required",
                    candidate.coordinates_angstrom.len()
                ));
            }
            if !candidate.coordinates_angstrom.iter().all(|point| point.is_finite()) {
                return contract_violation(format!(
                    "selection slot {slot} carries non-finite coordinates"
                ));
            }
            if !candidate.coarse_score.is_finite() || !candidate.detailed_score.is_finite() {
                return contract_violation(format!(
                    "selection slot {slot} carries a non-finite score"
                ));
            }
            if !candidate.anchor_fit_rmsd_angstrom.is_finite() {
                return contract_violation(format!(
                    "selection slot {slot} carries a non-finite anchor fit RMSD"
                ));
            }
            if let Some(gap) = candidate.minimum_receptor_gap_angstrom {
                if !gap.is_finite() {
                    return contract_violation(format!(
                        "selection slot {slot} carries a non-finite receptor gap"
                    ));
                }
            }
            if rows[slot].is_some() {
                return contract_violation(format!(
                    "selection slot {slot} was assembled twice"
                ));
            }
            coarse_scores.push(candidate.coarse_score);
            detailed_scores.push(candidate.detailed_score);
            rows[slot] = Some(SelectionRow {
                slot_index: slot,
                identity_key: candidate.key,
                placement_mode: candidate.placement_mode,
                coordinates_angstrom: candidate.coordinates_angstrom.clone(),
                anchor_fit_rmsd_angstrom: candidate.anchor_fit_rmsd_angstrom,
                coarse_score: candidate.coarse_score,
                detailed_score: candidate.detailed_score,
                minimum_receptor_gap_angstrom: candidate.minimum_receptor_gap_angstrom,
            });
        }
        if !slots_seen.iter().all(|seen| *seen) {
            return contract_violation("coarse indices do not cover all 64 slots");
        }
        let rows = rows
            .into_iter()
            .map(|row| row.expect("complete permutation guarantees every slot"))
            .collect();
        Ok((rows, coarse_scores, detailed_scores))
    }

    fn require_complete_permutation(indices: &[usize], label: &str) -> Result<(), SearchError> {
        if indices.len() != SELECTION_SLOT_COUNT {
            return contract_violation(format!("{label} length is not 64"));
        }
        let mut seen = vec![false; SELECTION_SLOT_COUNT];
        for &index in indices {
            if index >= SELECTION_SLOT_COUNT {
                return contract_violation(format!("{label} contains an out-of-range index"));
            }
            if seen[index] {
                return contract_violation(format!("{label} contains a duplicate index"));
            }
            seen[index] = true;
        }
        Ok(())
    }

    fn contract_violation<T>(detail: impl Into<String>) -> Result<T, SearchError> {
        Err(SearchError::new(
            SearchErrorCode::InternalInvariant,
            detail.into(),
        ))
    }

    fn selection_digest(domain: &str, payload: &[u8]) -> [u8; 32] {
        let mut hasher = crate::sha256::Sha256::new();
        hasher.update(domain.as_bytes());
        hasher.update(&[0]);
        hasher.update(&(payload.len() as u64).to_be_bytes());
        hasher.update(payload);
        hasher.finalize()
    }

    /// Unframed SHA-256 hex helper exposed so authored FC02 tests and the A3
    /// auditor can re-hash evidence bytes without duplicating the primitive.
    pub fn selection_sha256_hex(payload: &[u8]) -> String {
        let mut hasher = crate::sha256::Sha256::new();
        hasher.update(payload);
        hex_digest(hasher.finalize())
    }

    /// Domain-separated digest of an external event payload.
    ///
    /// This is exactly the digest the 1.1 terminal marker binds in
    /// `event_payload_sha256`. It is exposed so an evidence verifier can
    /// recompute the binding without trusting the marker, and it is one-way:
    /// the payload can never contain this digest, an `event_id`, or the marker
    /// digest it precedes.
    #[must_use]
    pub fn selection_event_payload_sha256(payload: &[u8]) -> String {
        hex_digest(selection_digest(EVENT_PAYLOAD_DOMAIN, payload))
    }

    fn identity_key_bytes(key: &CandidateKey) -> [u8; 21] {
        let mut bytes = [0u8; 21];
        bytes[0..4].copy_from_slice(&key.orientation_index.to_be_bytes());
        bytes[4..8].copy_from_slice(&key.primary_surface_id.0.to_be_bytes());
        bytes[8..12].copy_from_slice(&key.primary_ligand_anchor_id.0.to_be_bytes());
        match (key.secondary_surface_id, key.secondary_ligand_anchor_id) {
            (Some(surface), Some(anchor)) => {
                bytes[12] = 1;
                bytes[13..17].copy_from_slice(&surface.0.to_be_bytes());
                bytes[17..21].copy_from_slice(&anchor.0.to_be_bytes());
            }
            _ => {
                bytes[12] = 0;
            }
        }
        bytes
    }

    fn canonical_coordinates(rows: &[SelectionRow], order: &[usize]) -> Vec<u8> {
        // Frozen payload: u64be(row count) then, per row in selection order,
        // u64be(slot), 32-byte identity-key digest, then 48 * 3 f64be.
        let mut bytes = Vec::new();
        bytes.extend_from_slice(&(order.len() as u64).to_be_bytes());
        for &index in order {
            let Some(row) = rows.get(index) else {
                continue;
            };
            bytes.extend_from_slice(&(row.slot_index as u64).to_be_bytes());
            bytes.extend_from_slice(&sha256_bytes(&identity_key_bytes(&row.identity_key)));
            for position in &row.coordinates_angstrom {
                for value in [position.x, position.y, position.z] {
                    bytes.extend_from_slice(&value.to_bits().to_be_bytes());
                }
            }
        }
        bytes
    }

    fn canonical_identity_keys(rows: &[SelectionRow], order: &[usize]) -> Vec<u8> {
        let mut bytes = Vec::new();
        for &index in order {
            let Some(row) = rows.get(index) else {
                continue;
            };
            bytes.extend_from_slice(&sha256_bytes(&identity_key_bytes(&row.identity_key)));
        }
        bytes
    }

    fn canonical_slot_indices() -> Vec<u8> {
        let mut bytes = Vec::new();
        for slot in 0..SELECTION_SLOT_COUNT {
            bytes.extend_from_slice(&(slot as u32).to_be_bytes());
        }
        bytes
    }

    fn canonical_indices(coarse: &[usize], refinement: &[usize]) -> Vec<u8> {
        let mut bytes = Vec::new();
        for index in coarse.iter().chain(refinement.iter()) {
            bytes.extend_from_slice(&(*index as u32).to_be_bytes());
        }
        bytes
    }

    fn canonical_scores(coarse: &[f64], detailed: &[f64]) -> Vec<u8> {
        let mut bytes = Vec::new();
        for score in coarse.iter().chain(detailed.iter()) {
            bytes.extend_from_slice(&score.to_bits().to_be_bytes());
        }
        bytes
    }

    fn canonical_signal_metadata(rows: &[SelectionRow], order: &[usize]) -> Vec<u8> {
        // 64 rows of 28 bytes: u8 placement mode, u8 reserved 0, u16be 0,
        // f64be anchor-fit RMSD, f64be minimum receptor gap (NaN when absent),
        // u64be slot index.
        let mut bytes = Vec::new();
        for &index in order {
            let Some(row) = rows.get(index) else {
                continue;
            };
            bytes.push(row.placement_mode as u8);
            bytes.push(0);
            bytes.extend_from_slice(&0u16.to_be_bytes());
            bytes.extend_from_slice(&row.anchor_fit_rmsd_angstrom.to_bits().to_be_bytes());
            let gap = row
                .minimum_receptor_gap_angstrom
                .unwrap_or(f64::NAN);
            bytes.extend_from_slice(&gap.to_bits().to_be_bytes());
            bytes.extend_from_slice(&(row.slot_index as u64).to_be_bytes());
        }
        bytes
    }

    #[cfg(all(test, feature = "research-instrumentation"))]
    mod snapshot_order_tests {
        use super::*;
        use crate::geometry::Vec3;
        use crate::model::{AnchorId, CandidateKey, PlacementMode, SurfaceId};

        fn candidate(slot: usize) -> crate::surface::Candidate {
            crate::surface::Candidate {
                slot_index: slot,
                key: CandidateKey {
                    orientation_index: slot as u32,
                    primary_surface_id: SurfaceId(1),
                    primary_ligand_anchor_id: AnchorId(2),
                    secondary_surface_id: None,
                    secondary_ligand_anchor_id: None,
                },
                placement_mode: PlacementMode::DualAnchor,
                coordinates_angstrom: vec![Vec3::new(0.0, 0.0, 0.0); SELECTION_PINNED_LIGAND_ATOMS],
                anchor_alignment_cosine: 1.0,
                anchor_fit_rmsd_angstrom: 0.5,
                coarse_score: slot as f64,
                detailed_score: (slot as f64) + 0.25,
                energy_kcal_per_mol: 0.0,
                minimum_receptor_gap_angstrom: Some(1.0),
                #[cfg(feature = "research-instrumentation")]
                energy_terms: None,
            }
        }

        fn candidates() -> Vec<crate::surface::Candidate> {
            (0..SELECTION_SLOT_COUNT).map(candidate).collect()
        }

        fn order() -> Vec<usize> {
            (0..SELECTION_SLOT_COUNT).collect()
        }

        #[test]
        fn c01_native_order_zero_to_sixty_three() {
            let (rows, coarse, detailed) =
                selection_rows_in_slot_order(&candidates(), &order()).unwrap();
            assert_eq!(rows.len(), 64);
            assert_eq!(coarse.len(), 64);
            assert_eq!(detailed.len(), 64);
        }

        #[test]
        fn c02_first_candidate_is_slot_thirty_nine() {
            let mut indices = order();
            indices.rotate_left(39);
            let (rows, coarse, _) = selection_rows_in_slot_order(&candidates(), &indices).unwrap();
            assert_eq!(indices[0], 39);
            assert_eq!(coarse[0], 39.0);
            assert!(rows.iter().enumerate().all(|(slot, row)| row.slot_index == slot));
        }

        #[test]
        fn c03_reverse_native_order() {
            let indices: Vec<usize> = (0..SELECTION_SLOT_COUNT).rev().collect();
            let (rows, coarse, _) = selection_rows_in_slot_order(&candidates(), &indices).unwrap();
            assert_eq!(coarse[0], 63.0);
            assert_eq!(rows[0].coarse_score, 0.0);
            assert_eq!(rows[63].coarse_score, 63.0);
        }

        #[test]
        fn c04_refinement_order_may_differ_from_coarse() {
            let refinement: Vec<usize> = (0..SELECTION_SLOT_COUNT).rev().collect();
            assert!(require_complete_permutation(&refinement, "refinement indices").is_ok());
            assert_ne!(
                canonical_indices(&order(), &order()),
                canonical_indices(&order(), &refinement)
            );
        }

        #[test]
        fn c05_duplicate_coarse_index_rejected() {
            let mut indices = order();
            indices[1] = indices[0];
            assert!(selection_rows_in_slot_order(&candidates(), &indices).is_err());
        }

        #[test]
        fn c06_two_candidates_with_same_slot_rejected() {
            let mut all = candidates();
            all[63] = candidate(5);
            assert!(selection_rows_in_slot_order(&all, &order()).is_err());
        }

        #[test]
        fn c07_incomplete_coarse_list_rejected() {
            let indices = order()[..63].to_vec();
            assert!(selection_rows_in_slot_order(&candidates(), &indices).is_err());
        }

        #[test]
        fn c08_out_of_range_coarse_index_rejected() {
            let mut indices = order();
            indices[0] = SELECTION_SLOT_COUNT;
            assert!(selection_rows_in_slot_order(&candidates(), &indices).is_err());
        }

        #[test]
        fn c09_out_of_range_slot_rejected() {
            let mut all = candidates();
            all[0].slot_index = SELECTION_SLOT_COUNT;
            assert!(selection_rows_in_slot_order(&all, &order()).is_err());
        }

        #[test]
        fn c10_rows_are_slot_ordered_even_when_selection_is_not() {
            let mut indices = order();
            indices.swap(0, 39);
            let (rows, _, _) = selection_rows_in_slot_order(&candidates(), &indices).unwrap();
            for (slot, row) in rows.iter().enumerate() {
                assert_eq!(row.slot_index, slot);
            }
        }

        #[test]
        fn c11_native_order_is_preserved_in_scores() {
            let mut indices = order();
            indices.swap(0, 39);
            let (_, coarse, _) = selection_rows_in_slot_order(&candidates(), &indices).unwrap();
            assert_eq!(coarse[0], 39.0);
            assert_eq!(coarse[39], 0.0);
        }

        #[test]
        fn c12_score_and_identity_stay_with_their_slot() {
            let mut indices = order();
            indices.swap(0, 39);
            let (rows, _, _) = selection_rows_in_slot_order(&candidates(), &indices).unwrap();
            assert_eq!(rows[39].coarse_score, 39.0);
            assert_eq!(rows[39].identity_key.orientation_index, 39);
            assert_eq!(rows[0].coarse_score, 0.0);
        }

        #[test]
        fn c13_native_digest_is_order_sensitive() {
            let forward = order();
            let mut swapped = order();
            swapped.swap(0, 1);
            assert_ne!(
                canonical_indices(&forward, &forward),
                canonical_indices(&swapped, &forward)
            );
        }

        #[test]
        fn c14_assembly_is_deterministic() {
            let first = selection_rows_in_slot_order(&candidates(), &order()).unwrap();
            let second = selection_rows_in_slot_order(&candidates(), &order()).unwrap();
            assert_eq!(first.0.len(), second.0.len());
            assert_eq!(first.1, second.1);
            assert_eq!(first.2, second.2);
        }

        #[test]
        fn c15_rows_use_candidate_slot_not_array_position() {
            let mut swapped = candidates();
            swapped[0].slot_index = 1;
            swapped[1].slot_index = 0;
            let (rows, coarse, _) =
                selection_rows_in_slot_order(&swapped, &order()).unwrap();
            assert_eq!(rows[0].slot_index, 0);
            assert_eq!(rows[0].coarse_score, 1.0);
            assert_eq!(rows[1].slot_index, 1);
            assert_eq!(rows[1].coarse_score, 0.0);
            assert_eq!(coarse[0], 0.0);
        }

        #[test]
        fn c16_canonical_coordinates_match_direct_slot_bytes() {
            let rows = selection_rows_in_slot_order(&candidates(), &order()).unwrap().0;
            let direct: Vec<u8> = rows
                .iter()
                .flat_map(|row| {
                    let mut bytes = Vec::new();
                    bytes.extend_from_slice(&(row.slot_index as u64).to_be_bytes());
                    bytes.extend_from_slice(&sha256_bytes(&identity_key_bytes(&row.identity_key)));
                    for position in &row.coordinates_angstrom {
                        for value in [position.x, position.y, position.z] {
                            bytes.extend_from_slice(&value.to_bits().to_be_bytes());
                        }
                    }
                    bytes
                })
                .collect();
            let mut expected = (SELECTION_SLOT_COUNT as u64).to_be_bytes().to_vec();
            expected.extend_from_slice(&direct);
            assert_eq!(canonical_coordinates(&rows, &order()), expected);
            let reverse: Vec<usize> = (0..SELECTION_SLOT_COUNT).rev().collect();
            let forward = canonical_coordinates(&rows, &order());
            let backward = canonical_coordinates(&rows, &reverse);
            assert_ne!(forward, backward);
            assert_eq!(backward.len(), forward.len());
        }

        #[test]
        fn c18_mapping_rejects_out_of_range_candidate_index() {
            let mut indices = order();
            indices[0] = SELECTION_SLOT_COUNT;
            let error = selection_slots(&candidates(), &indices, "coarse").unwrap_err();
            assert!(error.detail().contains("out of range"));
        }

        #[test]
        /// The product rejects a duplicate index through
        /// `require_complete_permutation` (see the call it guards): the
        /// "resolves slot .. more than once" message lives in
        /// `selection_rows_in_slot_order` and is unreachable from this entry.
        #[test]
        fn c19_mapping_rejects_duplicate_candidate_index() {
            let mut indices = order();
            indices[1] = indices[0];
            let error = selection_slots(&candidates(), &indices, "coarse").unwrap_err();
            assert!(
                error.detail().contains("duplicate index"),
                "{}",
                error.detail()
            );
            assert!(!error.detail().contains("slot 1"), "{}", error.detail());
        }

        #[test]
        fn c20_mapping_uses_allocation_slot_not_position() {
            let mut all = candidates();
            all.swap(0, 5);
            let slots = selection_slots(&all, &order(), "coarse").unwrap();
            assert_eq!(slots.len(), 64);
            assert_eq!(slots[0], 5);
            assert_eq!(slots[5], 0);
            let (rows, _, _) = selection_rows_in_slot_order(&all, &order()).unwrap();
            assert!(rows.iter().enumerate().all(|(slot, row)| row.slot_index == slot));
        }

        /// Pigeonhole: with 64 slots and 64 indices, an absent slot forces a
        /// duplicate index, so the duplicate branch fires before any slot
        /// reporting. A set that is not 64 long is `c17`.
        #[test]
        fn c21_mapping_rejects_missing_slot() {
            let mut all = candidates();
            all[63] = candidate(5);
            let error = selection_slots(&all, &order(), "coarse").unwrap_err();
            assert!(
                error.detail().contains("duplicate index"),
                "{}",
                error.detail()
            );
            assert!(!error.detail().contains("slot 5"), "{}", error.detail());
        }

        #[test]
        fn c17_incomplete_candidate_set_is_rejected_at_snapshot_assembly() {
            let all: Vec<crate::surface::Candidate> =
                (0..SELECTION_SLOT_COUNT - 1).map(candidate).collect();
            let indices: Vec<usize> = (0..SELECTION_SLOT_COUNT - 1).collect();
            let error = selection_rows_in_slot_order(&all, &indices)
                .expect_err("incomplete candidate set must not become a success snapshot");
            assert_eq!(error.code(), SearchErrorCode::InternalInvariant);
            assert!(
                error.detail().contains("coarse indices length is not 64"),
                "{}",
                error.detail()
            );
        }
    }

/// R53E contract 2: a terminal commit projected by two marker generations
/// carries two different event ids. Identity is decided on the terminal
/// fields, and a disagreement preserves the existing row instead of doubling
/// or rewriting the log.
#[cfg(all(test, feature = "research-instrumentation"))]
mod external_counters_tests {
    use super::*;

    fn scratch_root(label: &str) -> SelectionEvidenceRoot {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .expect("clock after epoch")
            .as_nanos();
        let path = std::env::temp_dir()
            .join(format!("o24-ext-{label}-{}-{nanos}", std::process::id()));
        SelectionEvidenceRoot::open(&path).expect("test evidence root opens")
    }

    #[test]
    fn each_judgement_maps_to_its_own_counter() {
        let mut report = SelectionExternalLogReconcileReport::default();
        assert_eq!(report, SelectionExternalLogReconcileReport::default());
        assert!(report.is_complete());
        for judgement in [
            ExternalProjectionJudgement::Appended,
            ExternalProjectionJudgement::CrossGenerationEquivalent,
            ExternalProjectionJudgement::Conflict,
            ExternalProjectionJudgement::Indeterminate,
            ExternalProjectionJudgement::TornTail,
            ExternalProjectionJudgement::Blocked,
            ExternalProjectionJudgement::ConflictingDuplicate,
            ExternalProjectionJudgement::SameIdDuplicate,
            ExternalProjectionJudgement::Appended,
        ] {
            report.record(judgement);
        }
        assert_eq!(
            report.examined, 0,
            "examined counts reconciler events; record only buckets a judgement"
        );
        assert_eq!(report.appended, 2, "only Appended is an append");
        assert_eq!(
            report.equivalent, 1,
            "cross-generation dedupe has its own counter"
        );
        assert_eq!(report.conflict, 1);
        assert_eq!(report.indeterminate, 1);
        assert_eq!(report.already_present, 1);
        assert_eq!(
            report.deferred, 3,
            "blocked, torn tail and conflicting duplicates are deferrals"
        );
        assert!(!report.is_complete());
    }

    #[test]
    fn equivalent_is_a_measured_zero_not_a_deferral() {
        let mut report = SelectionExternalLogReconcileReport::default();
        report.record(ExternalProjectionJudgement::CrossGenerationEquivalent);
        assert_eq!(report.appended, 0);
        assert_eq!(report.deferred, 0);
        assert_eq!(report.equivalent, 1);
        assert!(report.is_complete(), "dedupe never counts as a deferral");
        assert_eq!(
            SelectionExternalLogReconcileReport::default().equivalent,
            0
        );
    }

    #[test]
    fn empty_reconciliation_is_measured_zero() {
        let root = scratch_root("counters-empty");
        let report = root.reconcile_external_log().expect("empty reconcile");
        assert_eq!(
            report,
            SelectionExternalLogReconcileReport::default(),
            "no runs: every counter is zero"
        );
        assert!(report.is_complete());
    }

    #[test]
    fn torn_tail_is_classified_before_counting() {
        let root = scratch_root("counters-torn");
        std::fs::create_dir_all(root.path()).expect("root directory");
        std::fs::write(root.external_log_path(), "{\"event_id\":\"trunc")
            .expect("log written");
        let outcome = judge_external_append(&root, "{\"event_id\":\"0123\"}", "0123");
        assert_eq!(outcome.judgement, ExternalProjectionJudgement::TornTail);
        assert_eq!(outcome.status, SelectionExternalLogStatus::Deferred);
        let mut report = SelectionExternalLogReconcileReport::default();
        report.record(outcome.judgement);
        assert_eq!(report.deferred, 1);
        assert!(!report.is_complete());
    }
}

#[cfg(all(test, feature = "research-instrumentation"))]
mod external_identity_tests {
    use super::*;

    fn unique_root(label: &str) -> SelectionEvidenceRoot {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .expect("clock after epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "o24-ext-{label}-{}-{nanos}",
            std::process::id()
        ));
        SelectionEvidenceRoot::open(&path).expect("test evidence root opens")
    }

    fn digest(seed: &[u8]) -> String {
        hex_digest(sha256_bytes(seed))
    }

    fn terminal_line(
        token: &str,
        status: &str,
        receipt: Option<&str>,
        ledger_key: &str,
        ledger: Option<&str>,
        id: &str,
    ) -> String {
        let receipt = receipt.map_or_else(|| "null".to_owned(), |value| format!("\"{value}\""));
        let ledger = if ledger_key.is_empty() {
            String::new()
        } else {
            let value = ledger.map_or_else(|| "null".to_owned(), |value| format!("\"{value}\""));
            format!("\"{ledger_key}\":{value},")
        };
        format!(
            "{{\"admission_token_sha256\":\"{token}\",\"created_at\":\"2026-12-08T00:00:00Z\",\"event\":\"SUCCESS_TERMINAL\",{ledger}\"event_id\":\"{id}\",\"receipt_sha256\":{receipt},\"terminal_status\":\"{status}\"}}"
        )
    }

    fn write_log(root: &SelectionEvidenceRoot, lines: &[String]) {
        std::fs::create_dir_all(root.path()).expect("root directory");
        std::fs::write(root.external_log_path(), lines.join("\n") + "\n").expect("log written");
    }

    #[test]
    fn cross_generation_equivalent_terminal_is_not_appended_twice() {
        let root = unique_root("equivalent");
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let ledger = digest(b"ledger");
        let legacy_id = digest(b"legacy-event");
        let current_id = digest(b"current-event");
        write_log(
            &root,
            &[terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "ledger_sha256",
                Some(&ledger),
                &legacy_id,
            )],
        );
        let before = std::fs::read(root.external_log_path()).expect("log readable");
        let candidate = terminal_line(
            &token,
            "SUCCESS",
            Some(&receipt),
            "ledger_document_sha256",
            Some(&ledger),
            &current_id,
        );
        let (status, error) = append_external_event_once(&root, &candidate, &current_id);
        assert_eq!(status, SelectionExternalLogStatus::AlreadyPresent);
        assert!(error.is_none());
        let after = std::fs::read(root.external_log_path()).expect("log readable");
        assert_eq!(before, after, "different generation, same event: no write");
    }

    #[test]
    fn conflicting_receipt_is_reported_and_preserved() {
        let root = unique_root("conflict");
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let other_receipt = digest(b"other-receipt");
        let ledger = digest(b"ledger");
        let legacy_id = digest(b"legacy-event");
        let current_id = digest(b"current-event");
        write_log(
            &root,
            &[terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "ledger_sha256",
                Some(&ledger),
                &legacy_id,
            )],
        );
        let before = std::fs::read(root.external_log_path()).expect("log readable");
        let candidate = terminal_line(
            &token,
            "SUCCESS",
            Some(&other_receipt),
            "ledger_document_sha256",
            Some(&ledger),
            &current_id,
        );
        let (status, error) = append_external_event_once(&root, &candidate, &current_id);
        assert_eq!(status, SelectionExternalLogStatus::Deferred);
        let error = error.expect("conflict error");
        assert_eq!(error.code(), SearchErrorCode::InternalInvariant);
        assert!(error.detail().contains("conflicting identity"));
        assert!(error.detail().contains("receipt_sha256"));
        let after = std::fs::read(root.external_log_path()).expect("log readable");
        assert_eq!(before, after, "conflict never rewrites the log");
    }

    #[test]
    fn missing_reference_is_indeterminate_and_preserved() {
        let root = unique_root("indeterminate");
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let legacy_id = digest(b"legacy-event");
        let current_id = digest(b"current-event");
        write_log(
            &root,
            &[terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "",
                None,
                &legacy_id,
            )],
        );
        let candidate = terminal_line(
            &token,
            "SUCCESS",
            Some(&receipt),
            "ledger_document_sha256",
            Some(&digest(b"ledger")),
            &current_id,
        );
        let (status, error) = append_external_event_once(&root, &candidate, &current_id);
        assert_eq!(status, SelectionExternalLogStatus::Deferred);
        let error = error.expect("indeterminate error");
        assert!(error.detail().contains("cannot be determined"));
        assert!(error.detail().contains("ledger_sha256"));
    }

    #[test]
    fn same_id_does_not_hide_a_conflict_on_another_record() {
        let root = unique_root("same-id-conflict");
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let ledger = digest(b"ledger");
        let id = digest(b"event");
        let text = terminal_line(
            &token,
            "SUCCESS",
            Some(&receipt),
            "ledger_document_sha256",
            Some(&ledger),
            &id,
        );
        let other = terminal_line(
            &token,
            "SUCCESS",
            Some(&digest(b"other-receipt")),
            "ledger_sha256",
            Some(&ledger),
            &digest(b"other-event"),
        );
        write_log(&root, &[other, text.clone()]);
        let (status, error) = append_external_event_once(&root, &text, &id);
        assert_eq!(status, SelectionExternalLogStatus::Deferred);
        assert!(error
            .expect("conflict error")
            .detail()
            .contains("conflicting identity"));
    }

    #[test]
    fn explicit_null_is_not_a_missing_ledger_field() {
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let candidate = external_terminal_record(
            &terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "ledger_sha256",
                Some(&digest(b"ledger")),
                &digest(b"candidate"),
            ),
            &digest(b"candidate"),
        )
        .expect("candidate record");
        let null_document = format!(
            "{{\"admission_token_sha256\":\"{token}\",\"event_id\":\"{}\",\"ledger_document_sha256\":null,\"ledger_sha256\":\"{}\",\"receipt_sha256\":\"{receipt}\",\"terminal_status\":\"SUCCESS\"}}",
            digest(b"legacy"),
            digest(b"ledger")
        );
        let legacy = external_terminal_record(&null_document, &digest(b"legacy"))
            .expect("legacy record");
        assert!(matches!(
            external_identity_judgement(&[legacy], &candidate),
            Some(ExternalIdentityJudgement::Conflict { .. })
        ));
    }

    #[test]
    fn concurrent_equivalent_terminal_appends_once() {
        let root = unique_root("concurrent-equivalent");
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let ledger = digest(b"ledger");
        let barrier = std::sync::Barrier::new(2);
        let mut texts = Vec::new();
        for seed in [b"gen-a", b"gen-b"] {
            let id = digest(seed);
            let key = if seed == b"gen-a" {
                "ledger_sha256"
            } else {
                "ledger_document_sha256"
            };
            texts.push((
                id.clone(),
                terminal_line(
                    &token,
                    "SUCCESS",
                    Some(&receipt),
                    key,
                    Some(&ledger),
                    &id,
                ),
            ));
        }
        let outcomes = std::thread::scope(|scope| {
            let mut handles = Vec::new();
            for (id, text) in &texts {
                let barrier = &barrier;
                let root = &root;
                handles.push(scope.spawn(move || {
                    barrier.wait();
                    append_external_event_once(root, text, id).0
                }));
            }
            handles
                .into_iter()
                .map(|handle| handle.join().expect("thread joins"))
                .collect::<Vec<_>>()
        });
        assert_eq!(
            outcomes
                .iter()
                .filter(|status| **status == SelectionExternalLogStatus::Appended)
                .count(),
            1,
            "one append wins: {outcomes:?}"
        );
        let log = std::fs::read_to_string(root.external_log_path()).expect("log readable");
        assert_eq!(log.lines().count(), 1, "one terminal projection: {log:?}");
    }

    #[test]
    fn concurrent_conflicting_terminal_appends_once_and_defers_the_other() {
        let root = unique_root("concurrent-conflict");
        let token = digest(b"token");
        let ledger = digest(b"ledger");
        let barrier = std::sync::Barrier::new(2);
        let mut texts = Vec::new();
        for seed in [b"a", b"b"] {
            let id = digest(seed);
            texts.push((
                id.clone(),
                terminal_line(
                    &token,
                    "SUCCESS",
                    Some(&digest(seed)),
                    "ledger_document_sha256",
                    Some(&ledger),
                    &id,
                ),
            ));
        }
        let outcomes = std::thread::scope(|scope| {
            let mut handles = Vec::new();
            for (id, text) in &texts {
                let barrier = &barrier;
                let root = &root;
                handles.push(scope.spawn(move || {
                    barrier.wait();
                    append_external_event_once(root, text, id).0
                }));
            }
            handles
                .into_iter()
                .map(|handle| handle.join().expect("thread joins"))
                .collect::<Vec<_>>()
        });
        assert_eq!(
            outcomes
                .iter()
                .filter(|status| **status == SelectionExternalLogStatus::Appended)
                .count(),
            1,
            "only one terminal can be committed: {outcomes:?}"
        );
        let log = std::fs::read_to_string(root.external_log_path()).expect("log readable");
        assert_eq!(log.lines().count(), 1);
    }

    #[test]
    fn crash_boundaries_replay_idempotently_and_never_truncate() {
        let root = unique_root("crash-boundaries");
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let ledger = digest(b"ledger");
        let id = digest(b"event");
        let text = terminal_line(
            &token,
            "SUCCESS",
            Some(&receipt),
            "ledger_document_sha256",
            Some(&ledger),
            &id,
        );

        // Before the append: the log does not exist and the record is written.
        let (status, error) = append_external_event_once(&root, &text, &id);
        assert_eq!(status, SelectionExternalLogStatus::Appended);
        assert!(error.is_none());
        let after_append = std::fs::read(root.external_log_path()).expect("log readable");

        // After a complete durable record but before the caller observes it,
        // the replay is an idempotent AlreadyPresent with no new bytes.
        let (status, error) = append_external_event_once(&root, &text, &id);
        assert_eq!(status, SelectionExternalLogStatus::AlreadyPresent);
        assert!(error.is_none());
        assert_eq!(
            std::fs::read(root.external_log_path()).expect("log readable"),
            after_append
        );

        // A torn tail is deferred, never truncated or repaired.
        let torn = unique_root("crash-torn");
        write_log(&torn, &[text.clone()]);
        std::fs::write(torn.external_log_path(), format!("{text}")).expect("torn log");
        let (status, error) = append_external_event_once(&torn, &text, &id);
        assert_eq!(status, SelectionExternalLogStatus::Deferred);
        assert!(error
            .expect("torn tail error")
            .detail()
            .contains("torn record"));

        // Corruption in the middle is an error, not an append.
        let corrupt = unique_root("crash-corrupt");
        std::fs::create_dir_all(corrupt.path()).expect("root directory");
        std::fs::write(
            corrupt.external_log_path(),
            format!("{{\"event\":\"STARTED\"}}\n{}", after_append_string(&after_append)),
        )
        .expect("corrupt log");
        let (status, error) = append_external_event_once(&corrupt, &text, &id);
        assert_eq!(status, SelectionExternalLogStatus::Deferred);
        assert!(error
            .expect("corrupt middle error")
            .detail()
            .contains("malformed record"));
    }

    fn after_append_string(bytes: &[u8]) -> String {
        String::from_utf8(bytes.to_vec()).expect("utf8 log")
    }

    /// Child entry point for the cross-process race tests. It is a no-op
    /// unless the parent sets `R53E_CHILD_ROOT`; the parent re-executes this
    /// same test binary with `--exact` and a piped stdin gate.
    #[test]
    fn cross_process_append_worker() {
        let Ok(root) = std::env::var("R53E_CHILD_ROOT") else {
            return;
        };
        let text = std::env::var("R53E_CHILD_TEXT").expect("child text");
        let id = std::env::var("R53E_CHILD_ID").expect("child id");
        let out = std::env::var("R53E_CHILD_OUT").expect("child out");
        let mut gate = String::new();
        std::io::stdin()
            .read_line(&mut gate)
            .expect("the parent releases the gate");
        let evidence = SelectionEvidenceRoot::open(std::path::Path::new(&root))
            .expect("child evidence root");
        let (status, error) = append_external_event_once(&evidence, &text, &id);
        let detail = error.map_or_else(String::new, |error| error.detail().to_owned());
        std::fs::write(&out, format!("{status:?}|{detail}")).expect("child result");
    }

    /// A live evidence root already holds the run and lock directories; the
    /// append path creates them lazily, so two fresh processes would race on
    /// directory creation rather than on the log lock.
    fn live_root_layout(root: &SelectionEvidenceRoot) {
        std::fs::create_dir_all(root.path().join("runs").join("locks"))
            .expect("live root layout");
    }

    fn spawn_child(
        text: &str,
        id: &str,
        out: &std::path::Path,
        root: &SelectionEvidenceRoot,
    ) -> std::process::Child {
        let exe = std::env::current_exe().expect("test binary path");
        let child = std::process::Command::new(exe)
            .args([
                "--exact",
                "search::selection_api::external_identity_tests::cross_process_append_worker",
                "--nocapture",
            ])
            .env("R53E_CHILD_ROOT", root.path())
            .env("R53E_CHILD_TEXT", text)
            .env("R53E_CHILD_ID", id)
            .env("R53E_CHILD_OUT", out)
            .stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .spawn()
            .expect("child harness starts");
        child
    }

    fn release_and_wait(
        mut children: Vec<std::process::Child>,
        deadline: std::time::Duration,
    ) -> Vec<std::process::ExitStatus> {
        for child in &mut children {
            use std::io::Write as _;
            let stdin = child.stdin.as_mut().expect("piped stdin");
            stdin.write_all(b"go\n").expect("gate written");
        }
        let start = std::time::Instant::now();
        let mut statuses = Vec::new();
        for mut child in children {
            loop {
                match child.try_wait().expect("child status") {
                    Some(status) => {
                        statuses.push(status);
                        break;
                    }
                    None if start.elapsed() > deadline => {
                        let _ = child.kill();
                        panic!("child did not finish within {deadline:?}");
                    }
                    None => std::thread::sleep(std::time::Duration::from_millis(10)),
                }
            }
        }
        statuses
    }

    fn read_child_outcome(out: &std::path::Path) -> (String, String) {
        let text = std::fs::read_to_string(out).expect("child result readable");
        let (status, detail) = text.split_once('|').expect("child result shape");
        (status.to_owned(), detail.to_owned())
    }

    #[test]
    fn cross_process_equivalent_race_appends_once() {
        let root = unique_root("xproc-equivalent");
        live_root_layout(&root);
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let ledger = digest(b"ledger");
        let id_a = digest(b"gen-a");
        let id_b = digest(b"gen-b");
        let text_a = terminal_line(
            &token,
            "SUCCESS",
            Some(&receipt),
            "ledger_sha256",
            Some(&ledger),
            &id_a,
        );
        let text_b = terminal_line(
            &token,
            "SUCCESS",
            Some(&receipt),
            "ledger_document_sha256",
            Some(&ledger),
            &id_b,
        );
        let out_a = root.path().join("child-a.txt");
        let out_b = root.path().join("child-b.txt");
        let children = vec![
            spawn_child(&text_a, &id_a, &out_a, &root),
            spawn_child(&text_b, &id_b, &out_b, &root),
        ];
        let statuses = release_and_wait(children, std::time::Duration::from_secs(60));
        assert!(statuses.iter().all(std::process::ExitStatus::success));
        let outcomes = vec![read_child_outcome(&out_a), read_child_outcome(&out_b)];
        let appended = outcomes
            .iter()
            .filter(|(status, _)| status == "Appended")
            .count();
        assert_eq!(appended, 1, "exactly one process appends: {outcomes:?}");
        let log = std::fs::read_to_string(root.external_log_path()).expect("log readable");
        assert_eq!(log.lines().count(), 1, "one terminal projection: {log:?}");
        // The loser must be judged Equivalent on a retry after the race.
        let loser_text = if outcomes[0].0 == "Appended" {
            &text_b
        } else {
            &text_a
        };
        let loser_id = if outcomes[0].0 == "Appended" {
            &id_b
        } else {
            &id_a
        };
        let (retry_status, retry_error) = append_external_event_once(&root, loser_text, loser_id);
        assert_eq!(retry_status, SelectionExternalLogStatus::AlreadyPresent);
        assert!(retry_error.is_none());
        assert_eq!(std::fs::read_to_string(root.external_log_path()).unwrap(), log);
    }

    #[test]
    fn cross_process_conflict_race_appends_once_and_defers_the_other() {
        let root = unique_root("xproc-conflict");
        live_root_layout(&root);
        let token = digest(b"token");
        let ledger = digest(b"ledger");
        let id_a = digest(b"a");
        let id_b = digest(b"b");
        let text_a = terminal_line(
            &token,
            "SUCCESS",
            Some(&digest(b"receipt-a")),
            "ledger_document_sha256",
            Some(&ledger),
            &id_a,
        );
        let text_b = terminal_line(
            &token,
            "SUCCESS",
            Some(&digest(b"receipt-b")),
            "ledger_document_sha256",
            Some(&ledger),
            &id_b,
        );
        let out_a = root.path().join("child-a.txt");
        let out_b = root.path().join("child-b.txt");
        let children = vec![
            spawn_child(&text_a, &id_a, &out_a, &root),
            spawn_child(&text_b, &id_b, &out_b, &root),
        ];
        let statuses = release_and_wait(children, std::time::Duration::from_secs(60));
        assert!(statuses.iter().all(std::process::ExitStatus::success));
        let outcomes = vec![read_child_outcome(&out_a), read_child_outcome(&out_b)];
        assert_eq!(
            outcomes
                .iter()
                .filter(|(status, _)| status == "Appended")
                .count(),
            1,
            "only one terminal can be committed: {outcomes:?}"
        );
        let (loser_status, _loser_detail) = outcomes
            .iter()
            .find(|(status, _)| status != "Appended")
            .expect("one loser");
        assert_eq!(loser_status, "Deferred", "the loser never appends");
        let log = std::fs::read_to_string(root.external_log_path()).expect("log readable");
        assert_eq!(log.lines().count(), 1);
        let (winner_text, loser_text) = if outcomes[0].0 == "Appended" {
            (&text_a, &text_b)
        } else {
            (&text_b, &text_a)
        };
        assert_eq!(log.trim_end_matches('\n'), winner_text, "the loser leaves no payload");
        // After the race the conflict is directly observable: a later attempt
        // for the same admission acquires the lock and is judged by identity.
        let (status, error) = append_external_event_once(
            &root,
            loser_text,
            if outcomes[0].0 == "Appended" { &id_b } else { &id_a },
        );
        assert_eq!(status, SelectionExternalLogStatus::Deferred);
        let detail = error.expect("deferred with an error").detail().to_owned();
        assert!(
            detail.contains("conflicting identity"),
            "conflict is reported once the lock is taken: {detail}"
        );
    }

    #[test]
    fn conflict_outranks_equivalent_and_indeterminate() {
        let token = digest(b"token");
        let receipt = digest(b"receipt");
        let ledger = digest(b"ledger");
        let candidate = external_terminal_record(
            &terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "ledger_document_sha256",
                Some(&ledger),
                &digest(b"current"),
            ),
            &digest(b"current"),
        )
        .expect("candidate record");
        let equivalent = external_terminal_record(
            &terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "ledger_sha256",
                Some(&ledger),
                &digest(b"equivalent"),
            ),
            &digest(b"equivalent"),
        )
        .expect("equivalent record");
        let indeterminate = external_terminal_record(
            &terminal_line(&token, "SUCCESS", Some(&receipt), "", None, &digest(b"indet")),
            &digest(b"indet"),
        )
        .expect("indeterminate record");
        let conflict = external_terminal_record(
            &terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "ledger_sha256",
                Some(&digest(b"other-ledger")),
                &digest(b"conflict"),
            ),
            &digest(b"conflict"),
        )
        .expect("conflict record");
        assert!(matches!(
            external_identity_judgement(
                &[indeterminate.clone(), equivalent.clone()],
                &candidate
            ),
            Some(ExternalIdentityJudgement::Indeterminate { .. })
        ));
        assert!(matches!(
            external_identity_judgement(
                &[indeterminate, equivalent.clone(), conflict.clone()],
                &candidate
            ),
            Some(ExternalIdentityJudgement::Conflict { .. })
        ));
        assert!(matches!(
            external_identity_judgement(&[equivalent], &candidate),
            Some(ExternalIdentityJudgement::Equivalent { .. })
        ));
        assert!(external_identity_judgement(&[], &candidate).is_none());
        let same_id = external_terminal_record(
            &terminal_line(
                &token,
                "SUCCESS",
                Some(&receipt),
                "ledger_sha256",
                Some(&ledger),
                &candidate.event_id,
            ),
            &candidate.event_id,
        )
        .expect("same-id record");
        assert!(external_identity_judgement(&[same_id], &candidate).is_none());
    }
}

}

#[cfg(feature = "research-instrumentation")]
pub use selection_api::{
    select_candidates, selection_error_code_name, selection_manifest_sha256, selection_sha256_hex,
    SelectionAdmission,
    SelectionEnvelope, SelectionEvidence, SelectionEvidenceRoot, SelectionExternalLogReconcileReport,
    SelectionExternalLogStatus, SelectionFailure, SelectionLedger, SelectionLockOutcome,
    SelectionMetadata, SelectionProvenance, SelectionReceipt,
    SelectionReceiptKind, SelectionRow, SelectionSnapshot, SelectionStage,
    SelectionTerminalStatus, SELECTION_BLOCKED_ACTIVE_OWNER, SELECTION_EVIDENCE_CONFLICT,
    SELECTION_EVIDENCE_ROOT_ENV, SELECTION_EVIDENCE_SCHEMA_ID,
    SELECTION_EXTERNAL_LOG_SCHEMA_ID, SELECTION_FAILURE_LEDGER_SCHEMA_ID,
    SELECTION_LEDGER_SCHEMA_ID, SELECTION_PINNED_LIGAND_ATOMS, SELECTION_PINNED_RECEPTOR_ATOMS,
    SELECTION_RECEIPT_SCHEMA_ID, SELECTION_RECOVERED_INCOMPLETE, SELECTION_SCHEMA_ID,
    SELECTION_SLOT_COUNT, SELECTION_CLAIM_SCHEMA_ID,
    SELECTION_COMMIT_STATE_UNKNOWN, SELECTION_EVENT_PAYLOAD_SCHEMA_ID,
    SELECTION_TERMINAL_COMMIT_V2_SCHEMA_ID, selection_event_payload_sha256,
};

#[cfg(all(test, feature = "research-instrumentation"))]
static DUPLICATE_REFINEMENT_ARMED: std::sync::Mutex<Option<std::thread::ThreadId>> =
    std::sync::Mutex::new(None);

#[cfg(all(test, feature = "research-instrumentation"))]
fn arm_duplicate_refinement_slot() {
    let mut armed = DUPLICATE_REFINEMENT_ARMED
        .lock()
        .unwrap_or_else(|poison| poison.into_inner());
    *armed = Some(std::thread::current().id());
}

#[cfg(all(test, feature = "research-instrumentation"))]
fn take_duplicate_refinement_arm() -> bool {
    let mut armed = DUPLICATE_REFINEMENT_ARMED
        .lock()
        .unwrap_or_else(|poison| poison.into_inner());
    if armed.as_ref() == Some(&std::thread::current().id()) {
        *armed = None;
        return true;
    }
    false
}

#[cfg(all(test, feature = "research-instrumentation"))]
mod selection_assembly_tests {
    use super::*;
    use crate::model::{AnchorId, AnchorKind, LigandAnchor, LigandAtom, ReceptorAtom, SurfaceId, SurfaceSample};
    use crate::Vec3;

    fn fixture() -> SearchInput {
        let mut ligand_atoms = Vec::new();
        for x in 0..4 {
            for y in 0..4 {
                for z in 0..3 {
                    ligand_atoms.push(LigandAtom {
                        position_angstrom: Vec3::new(
                            (f64::from(x) - 1.5) * 2.5,
                            (f64::from(y) - 1.5) * 2.5,
                            (f64::from(z) - 1.0) * 2.5,
                        ),
                        vdw_radius_angstrom: 1.7,
                        epsilon_kcal_per_mol: 0.1,
                        charge_elementary: 0.0,
                    });
                }
            }
        }
        let mut receptor_atoms = Vec::new();
        let golden = std::f64::consts::PI * (3.0 - 5.0f64.sqrt());
        for index in 0..648 {
            let y = 1.0 - (index as f64 / 647.0) * 2.0;
            let radius = (1.0 - y * y).sqrt();
            let theta = golden * index as f64;
            receptor_atoms.push(ReceptorAtom {
                position_angstrom: Vec3::new(theta.cos() * radius, y, theta.sin() * radius)
                    .scale(15.0),
                vdw_radius_angstrom: 1.7,
                epsilon_kcal_per_mol: 0.1,
                charge_elementary: 0.0,
            });
        }
        SearchInput {
            source_seed: [0x42; 32],
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            legacy_all_atom_centroid: false,
            ligand_atoms,
            ligand_anchors: vec![LigandAnchor {
                id: AnchorId(1),
                atom_index: 0,
                direction: Vec3::new(0.0, 1.0, 0.0),
                kind: AnchorKind::Hydrophobe,
            }],
            receptor_atoms,
            surface_samples: vec![SurfaceSample {
                id: SurfaceId(1),
                position_angstrom: Vec3::new(0.0, 5.0, 0.0),
                outward_normal: Vec3::new(0.0, -1.0, 0.0),
                anchor_kind: AnchorKind::Hydrophobe,
            }],
        }
    }

    fn config() -> SearchConfig {
        SearchConfig {
            orientation_count: 64,
            generated_candidate_limit: 64,
            coarse_keep: 64,
            refinement_keep: 64,
            top_k: 10,
            refinement_steps: 12,
            ..SearchConfig::default()
        }
    }

    fn digest(hex: &str) -> [u8; 32] {
        let mut bytes = [0u8; 32];
        for (index, byte) in bytes.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&hex[index * 2..index * 2 + 2], 16).expect("hex digest");
        }
        bytes
    }

    fn hex_digest(value: [u8; 32]) -> String {
        let mut text = String::with_capacity(64);
        for byte in value {
            text.push_str(&format!("{byte:02x}"));
        }
        text
    }

    fn provenance() -> SelectionProvenance {
        SelectionProvenance::new(
            [0x44; 32],
            digest("0637893dfd200150187cbbf1e612ad01c8ccf8eaaf566365405334745064d938"),
            crate::selection_manifest_sha256("merged-authored-test"),
            [0x55; 32],
        )
        .expect("provenance digests are non-zero")
    }

    fn unique_root(label: &str) -> SelectionEvidenceRoot {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .expect("clock after epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "o24-lib-{label}-{}-{nanos}",
            std::process::id()
        ));
        SelectionEvidenceRoot::open(&path).expect("test evidence root opens")
    }

    fn run_selection(
        root: &SelectionEvidenceRoot,
        admission: &SelectionAdmission,
        token: [u8; 32],
    ) -> Result<SelectionSnapshot, SelectionFailure> {
        crate::select_candidates(
            &fixture(),
            &config(),
            Some(15_000_000),
            token,
            admission,
            root,
            &provenance(),
        )
    }

    #[test]
    fn admitted_run_with_duplicate_refinement_slot_fails_at_snapshot_assembly() {
        let root = unique_root("assembly-failure");
        let admission = SelectionAdmission::new_with_approval([0x11; 32]);
        let token = [0xe3; 32];
        arm_duplicate_refinement_slot();
        let failure = run_selection(&root, &admission, token)
            .expect_err("a duplicated refinement slot must fail inside snapshot assembly");
        assert_eq!(failure.failed_at_stage, SelectionStage::SnapshotAssembly);
        assert_eq!(failure.code(), SearchErrorCode::InternalInvariant);
        assert_eq!(
            failure.terminal_status,
            SelectionTerminalStatus::ContractViolation
        );
        assert!(
            failure
                .detail()
                .contains("refinement slots contains a duplicate index"),
            "{}",
            failure.detail()
        );
        assert!(failure.consumed_token);
        assert!(admission.is_consumed());
        let counters = failure.counters.expect("counters at the failure point");
        assert_eq!(counters.selector_pair_checks_total, 2_032_128);
        assert!(failure.evidence_written, "{:?}", failure.evidence_error);
        let run = failure
            .run_directory
            .clone()
            .expect("a staged failure publishes its run directory");
        let partial_path = failure
            .partial_snapshot_path
            .clone()
            .expect("partial snapshot path");
        let partial_digest = failure
            .partial_snapshot_sha256
            .expect("partial snapshot digest");
        let bytes = std::fs::read(&partial_path).expect("partial snapshot bytes");
        assert!(bytes.starts_with(b"O24R2MERGEDPARTIALSNAPSHOT\0"));
        assert_eq!(&bytes[27..31], &1u32.to_be_bytes(), "partial version");
        assert_eq!(
            &bytes[31..35],
            &3u32.to_be_bytes(),
            "contract violation terminal tag"
        );
        assert_eq!(
            &bytes[35..39],
            &12u32.to_be_bytes(),
            "snapshot assembly stage tag"
        );
        let flags = bytes[170];
        assert_eq!(flags & !0b1_1111, 0, "only the five documented flags are set");
        assert_ne!(flags & 0b0000_1, 0, "counters present");
        assert_ne!(flags & 0b0001_0, 0, "placement completed");
        assert_ne!(flags & 0b0010_0, 0, "coarse completed");
        assert_ne!(flags & 0b0100_0, 0, "detailed completed");
        assert_ne!(flags & 0b1000_0, 0, "counters sealed");
        assert_eq!(crate::selection_sha256_hex(&bytes), hex_digest(partial_digest));

        let second = SelectionAdmission::new_with_approval([0x11; 32]);
        let replay = run_selection(&root, &second, token)
            .expect_err("a committed failure token is never re-entered");
        assert!(
            replay.detail().contains("ALREADY_COMMITTED"),
            "{}",
            replay.detail()
        );
        assert!(replay.consumed_token);
        assert!(!second.is_consumed());
        assert_eq!(replay.run_directory.clone(), Some(run));
        assert_eq!(
            std::fs::read(&partial_path).expect("partial snapshot remains"),
            bytes
        );

        let third = SelectionAdmission::new_with_approval([0x11; 32]);
        let snapshot = run_selection(&root, &third, [0xe4; 32])
            .expect("the arming is consumed by the failed run");
        assert_eq!(snapshot.rows.len(), SELECTION_SLOT_COUNT);
    }
}
