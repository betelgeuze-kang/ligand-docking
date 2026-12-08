use std::cell::RefCell;
use crate::geometry::{centroid, clamp_norm};
use crate::model::{EnergyForceEvaluator, SearchConfig};
use crate::surface::Candidate;
use crate::{Quaternion, SearchError, SearchErrorCode, Vec3};
#[cfg(feature = "research-instrumentation")]
use crate::backtracking::BacktrackingPolicy;
#[cfg(feature = "research-instrumentation")]
use crate::trajectory::{
    CandidateFailureKind, EvaluationFailureKind, EvaluationOutcome, EvaluationPhase,
    BacktrackingTrialObservation, FailureObservation, RefinementRecorder,
    RefinementStepObservation, StepDecision,
};

#[derive(Clone, Debug, Default)]
pub(crate) struct RefinementOutcome {
    pub evaluator_calls: usize,
    pub error: Option<SearchError>,
    #[cfg(feature = "research-instrumentation")]
    pub final_observation: Option<ResearchFinalObservation>,
    #[cfg(feature = "research-instrumentation")]
    pub last_valid_observation: Option<ResearchFinalObservation>,
    #[cfg(feature = "research-instrumentation")]
    pub stop_reason: Option<&'static str>,
}

#[cfg(not(feature = "research-instrumentation"))]
pub(crate) fn refine_candidate<E: EnergyForceEvaluator>(
    candidate: &mut Candidate,
    config: &SearchConfig,
    evaluator: &mut E,
) -> RefinementOutcome {
    let mut evaluator_calls = 0usize;
    let mut forces = vec![Vec3::default(); candidate.coordinates_angstrom.len()];
    for _ in 0..config.refinement_steps {
        evaluator_calls += 1;
        if let Err(error) = evaluate(evaluator, &candidate.coordinates_angstrom, &mut forces) {
            return RefinementOutcome {
                evaluator_calls,
                error: Some(error),
            };
        }
        if let Err(error) = rigid_step(&mut candidate.coordinates_angstrom, &forces, config) {
            return RefinementOutcome {
                evaluator_calls,
                error: Some(error),
            };
        }
    }
    evaluator_calls += 1;
    match evaluate(evaluator, &candidate.coordinates_angstrom, &mut forces) {
        Ok(energy) => {
            candidate.energy_kcal_per_mol = energy;
            RefinementOutcome {
                evaluator_calls,
                error: None,
            }
        }
        Err(error) => RefinementOutcome {
            evaluator_calls,
            error: Some(error),
        },
    }
}

#[cfg(feature = "research-instrumentation")]
pub(crate) fn refine_candidate<E: EnergyForceEvaluator>(
    candidate: &mut Candidate,
    config: &SearchConfig,
    evaluator: &mut E,
) -> RefinementOutcome {
    let mut recorder = crate::trajectory::NoopRecorder;
    refine_candidate_recorded(candidate, config, evaluator, &mut recorder)
}

#[cfg(feature = "research-instrumentation")]
struct TypedEvaluationError {
    error: SearchError,
    kind: EvaluationFailureKind,
}

#[cfg(feature = "research-instrumentation")]
struct EvaluatedEnergy {
    energy: f64,
    terms: Option<crate::short_range::EnergyTerms>,
}

#[cfg(feature = "research-instrumentation")]
#[derive(Clone, Debug, PartialEq)]
pub struct ResearchFinalObservation {
    pub coordinates_angstrom: Vec<[f64; 3]>,
    pub energy_kcal_per_mol: f64,
    pub force_vectors: Vec<[f64; 3]>,
    pub force_mean: [f64; 3],
    pub torque_mean: [f64; 3],
    pub centroid: [f64; 3],
}

#[cfg(feature = "research-instrumentation")]
#[cfg(test)]
pub(crate) static OBSERVATION_FAULT: std::sync::Mutex<Option<std::thread::ThreadId>> =
    std::sync::Mutex::new(None);

/// Test-only fault hook. The armed thread id is stored instead of a process wide
/// flag so a test that exercises the observer on another thread can never
/// observe this injection; a global bool leaked across parallel tests and made
/// the pure observation tests flaky.
#[cfg(feature = "research-instrumentation")]
#[cfg(test)]
fn observation_fault_active() -> bool {
    let armed = OBSERVATION_FAULT
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    let current = std::thread::current().id();
    armed.as_ref().is_some_and(|armed_id| *armed_id == current)
}

#[cfg(feature = "research-instrumentation")]
fn research_final_observation(
    coordinates: &[Vec3],
    forces: &[Vec3],
    energy: f64,
) -> Result<ResearchFinalObservation, SearchError> {
    #[cfg(test)]
    if observation_fault_active() {
        return Err(SearchError::new(
            SearchErrorCode::Evaluator,
            "injected observation failure",
        ));
    }
    if coordinates.is_empty() || coordinates.len() != forces.len() {
        return Err(SearchError::new(
            SearchErrorCode::InvalidConfiguration,
            "observation requires non-empty coordinates and one force per coordinate",
        ));
    }
    if !energy.is_finite()
        || coordinates.iter().any(|p| !p.x.is_finite() || !p.y.is_finite() || !p.z.is_finite())
        || forces.iter().any(|f| !f.x.is_finite() || !f.y.is_finite() || !f.z.is_finite())
    {
        return Err(SearchError::new(
            SearchErrorCode::Evaluator,
            "observation input contains a non-finite value",
        ));
    }
    let center = centroid(coordinates);
    let count = forces.len() as f64;
    let inv = 1.0 / count;
    let force_sum = forces
        .iter()
        .fold(Vec3::default(), |acc, force| acc.plus(*force))
        .scale(inv);
    let torque_sum = coordinates
        .iter()
        .zip(forces.iter())
        .fold(Vec3::default(), |acc, (position, force)| {
            acc.plus(position.minus(center).cross(*force))
        })
        .scale(inv);
    if !force_sum.x.is_finite()
        || !force_sum.y.is_finite()
        || !force_sum.z.is_finite()
        || !torque_sum.x.is_finite()
        || !torque_sum.y.is_finite()
        || !torque_sum.z.is_finite()
    {
        return Err(SearchError::new(
            SearchErrorCode::Evaluator,
            "observation accumulation overflowed",
        ));
    }
    Ok(ResearchFinalObservation {
        coordinates_angstrom: coordinates.iter().map(|p| [p.x, p.y, p.z]).collect(),
        energy_kcal_per_mol: energy,
        force_vectors: forces.iter().map(|f| [f.x, f.y, f.z]).collect(),
        force_mean: [force_sum.x, force_sum.y, force_sum.z],
        torque_mean: [torque_sum.x, torque_sum.y, torque_sum.z],
        centroid: [center.x, center.y, center.z],
    })
}

#[cfg(feature = "research-instrumentation")]
fn failure_observation(kind: CandidateFailureKind, detail: &str) -> FailureObservation {
    FailureObservation {
        kind,
        detail: crate::trajectory::bounded_error(&detail),
    }
}

#[cfg(feature = "research-instrumentation")]
fn evaluation_failure(error: SearchError, kind: EvaluationFailureKind) -> TypedEvaluationError {
    TypedEvaluationError { error, kind }
}

#[cfg(feature = "research-instrumentation")]
pub(crate) fn refine_candidate_recorded<E: EnergyForceEvaluator>(
    candidate: &mut Candidate,
    config: &SearchConfig,
    evaluator: &mut E,
    recorder: &mut impl RefinementRecorder,
) -> RefinementOutcome {
    let mut evaluator_calls = 0usize;
    let mut forces = vec![Vec3::default(); candidate.coordinates_angstrom.len()];
    let slot_index = candidate.slot_index;
    let mut pre_state = recorder.begin(slot_index, &candidate.coordinates_angstrom);
    let mut last_valid_observation: Option<ResearchFinalObservation> = None;
    for step_index in 0..config.refinement_steps {
        evaluator_calls += 1;
        let energy = match evaluate_typed(evaluator, &candidate.coordinates_angstrom, &mut forces) {
            Ok(evaluated) => evaluated.energy,
            Err(failure) => {
                recorder.evaluation(
                    pre_state,
                    slot_index,
                    step_index,
                    EvaluationPhase::PreStep,
                    None,
                    evaluation_outcome(failure.kind),
                );
                recorder.finish(
                    pre_state,
                    slot_index,
                    step_index,
                    None,
                    Some(failure_observation(
                        CandidateFailureKind::EvaluationFailed,
                        failure.error.detail(),
                    )),
                );
                recorder.account_evaluator_calls(evaluator_calls);
                return RefinementOutcome {
                    evaluator_calls,
                    error: Some(failure.error),
                    final_observation: None,
                    last_valid_observation,
                    stop_reason: Some("EvaluatorFailure"),
                };
            }
        };
        if recorder.captures_observation() {
            // Observation construction is a pure read of the evaluated state.
            // An invalid observation must not abort or alter the refinement.
            if let Ok(observation) = research_final_observation(
                &candidate.coordinates_angstrom,
                &forces,
                energy,
            ) {
                last_valid_observation = Some(observation);
            }
        }
        let evaluation_id = recorder.evaluation(
            pre_state,
            slot_index,
            step_index,
            EvaluationPhase::PreStep,
            Some(energy),
            EvaluationOutcome::Success,
        );
        let rigid = match rigid_step(&mut candidate.coordinates_angstrom, &forces, config) {
            Ok(rigid) => rigid,
            Err(error) => {
                recorder.finish(
                    pre_state,
                    slot_index,
                    step_index,
                    None,
                    Some(failure_observation(
                        CandidateFailureKind::InvalidProposal,
                        error.detail(),
                    )),
                );
                return RefinementOutcome {
                    evaluator_calls,
                    error: Some(error),
                    final_observation: None,
                    last_valid_observation,
                    stop_reason: Some("InvalidProposal"),
                };
            }
        };
        let proposed = recorder.proposal(slot_index, step_index, &candidate.coordinates_angstrom);
        if let (Some(pre), Some(committed), Some(evaluation)) = (pre_state, proposed, evaluation_id) {
            let _ = recorder.step(RefinementStepObservation {
                slot_index,
                step_index,
                evaluation_id: Some(evaluation),
                decision: StepDecision::CommitUnconditional,
                pre_state_id: Some(pre),
                proposed_state_id: proposed,
                committed_state_id: Some(committed),
                force_mean: Some([rigid.force_mean.x, rigid.force_mean.y, rigid.force_mean.z]),
                torque_mean: Some([rigid.torque_mean.x, rigid.torque_mean.y, rigid.torque_mean.z]),
                translation: Some([rigid.translation.x, rigid.translation.y, rigid.translation.z]),
                rotation_vector: Some([
                    rigid.rotation_vector.x,
                    rigid.rotation_vector.y,
                    rigid.rotation_vector.z,
                ]),
                error: None,
            });
        }
        pre_state = proposed;
    }
    evaluator_calls += 1;
    match evaluate_typed(evaluator, &candidate.coordinates_angstrom, &mut forces) {
        Ok(evaluated) => {
            candidate.energy_kcal_per_mol = evaluated.energy;
            if config.export_energy_terms {
                candidate.energy_terms = evaluated.terms;
            }
            let final_evaluation = recorder.evaluation(
                pre_state,
                slot_index,
                config.refinement_steps,
                EvaluationPhase::Final,
                Some(evaluated.energy),
                EvaluationOutcome::Success,
            );
            recorder.finish(
                pre_state,
                slot_index,
                config.refinement_steps,
                final_evaluation,
                None,
            );
            recorder.account_evaluator_calls(evaluator_calls);
            let observation = if recorder.captures_observation() {
                // Observer-only failure: keep the algorithm result unchanged.
                research_final_observation(
                    &candidate.coordinates_angstrom,
                    &forces,
                    evaluated.energy,
                )
                .ok()
            } else {
                None
            };
            RefinementOutcome {
                evaluator_calls,
                error: None,
                final_observation: observation.clone(),
                last_valid_observation: observation,
                stop_reason: Some("StepBudget"),
            }
        }
        Err(failure) => {
            recorder.evaluation(
                pre_state,
                slot_index,
                config.refinement_steps,
                EvaluationPhase::Final,
                None,
                evaluation_outcome(failure.kind),
            );
            recorder.finish(
                pre_state,
                slot_index,
                config.refinement_steps,
                None,
                Some(failure_observation(
                    CandidateFailureKind::EvaluationFailed,
                    failure.error.detail(),
                )),
            );
            recorder.account_evaluator_calls(evaluator_calls);
            RefinementOutcome {
                evaluator_calls,
                error: Some(failure.error),
                final_observation: None,
                last_valid_observation,
                stop_reason: Some("EvaluatorFailure"),
            }
        }
    }
}

#[cfg(feature = "research-instrumentation")]
pub(crate) fn refine_candidate_backtracking<E: EnergyForceEvaluator>(
    candidate: &mut Candidate,
    config: &SearchConfig,
    evaluator: &mut E,
    policy: BacktrackingPolicy,
) -> RefinementOutcome {
    use crate::backtracking::{run_evaluated, EvaluatedState, TrialFailure};

    let mut forces = vec![Vec3::default(); candidate.coordinates_angstrom.len()];
    let (energy, initial_terms) = match evaluate_typed(evaluator, &candidate.coordinates_angstrom, &mut forces) {
        Ok(evaluated) => (evaluated.energy, evaluated.terms),
        Err(failure) => {
            return RefinementOutcome {
                evaluator_calls: 1,
                error: Some(failure.error),
                final_observation: None,
                last_valid_observation: None,
                stop_reason: Some("EvaluatorFailure"),
            }
        }
    };
    let policy = BacktrackingPolicy {
        max_steps: policy.max_steps.min(config.refinement_steps),
        ..policy
    };
    let initial = EvaluatedState {
        pose: candidate.coordinates_angstrom.clone(),
        energy,
        data: (forces.clone(), initial_terms),
    };
    let result = match run_evaluated(
        initial,
        policy,
        |state, alpha| {
            let mut proposed = state.pose.clone();
            rigid_step_alpha(&mut proposed, &state.data.0, config, alpha).ok().map(|_| proposed)
        },
        |pose| {
            let mut trial_forces = vec![Vec3::default(); pose.len()];
            match evaluate_typed(evaluator, pose, &mut trial_forces) {
                Ok(evaluated) => Ok((evaluated.energy, (trial_forces, evaluated.terms))),
                Err(failure) => match failure.kind {
                    crate::trajectory::EvaluationFailureKind::EvaluatorFailure => {
                        Err(TrialFailure::Fatal(failure.error.detail().to_string()))
                    }
                    _ => Err(TrialFailure::Recoverable(failure.error.detail().to_string())),
                },
            }
        },
    ) {
        Ok(result) => result,
        Err(detail) => {
            return RefinementOutcome {
                evaluator_calls: 1,
                error: Some(SearchError::new(SearchErrorCode::InvalidConfiguration, detail)),
                final_observation: None,
                last_valid_observation: None,
                stop_reason: Some("InvalidConfiguration"),
            };
        }
    };
    candidate.coordinates_angstrom = result.state.pose;
    candidate.energy_kcal_per_mol = result.state.energy;
    if config.export_energy_terms {
        candidate.energy_terms = result.state.data.1;
    }
    let final_ok = result.stop_reason != crate::backtracking::BacktrackingStopReason::EvaluatorFailure;
    let last_valid_observation = None;
    RefinementOutcome {
        evaluator_calls: result.evaluator_calls,
        error: result
            .error
            .map(|detail| SearchError::new(SearchErrorCode::Evaluator, detail)),
        final_observation: final_ok.then(|| last_valid_observation.clone()).flatten(),
        last_valid_observation,
        stop_reason: Some(match result.stop_reason {
            crate::backtracking::BacktrackingStopReason::StepBudget => "StepBudget",
            crate::backtracking::BacktrackingStopReason::TrialsExhausted => "TrialsExhausted",
            crate::backtracking::BacktrackingStopReason::EvaluatorFailure => "EvaluatorFailure",
        }),
    }
}

#[cfg(feature = "research-instrumentation")]
pub(crate) fn refine_candidate_backtracking_recorded<E: EnergyForceEvaluator>(
    candidate: &mut Candidate,
    config: &SearchConfig,
    evaluator: &mut E,
    policy: BacktrackingPolicy,
    recorder: &mut impl RefinementRecorder,
) -> RefinementOutcome {
    refine_candidate_backtracking_recorded_with_index(candidate, config, evaluator, policy, recorder).0
}

#[cfg(feature = "research-instrumentation")]
fn refine_candidate_backtracking_recorded_with_index<E: EnergyForceEvaluator>(
    candidate: &mut Candidate,
    config: &SearchConfig,
    evaluator: &mut E,
    policy: BacktrackingPolicy,
    recorder: &mut impl RefinementRecorder,
) -> (RefinementOutcome, Option<usize>) {
    use crate::backtracking::{run_evaluated, EvaluatedState, TrialFailure};

    let slot_index = candidate.slot_index;
    let mut forces = vec![Vec3::default(); candidate.coordinates_angstrom.len()];
    let (energy, initial_terms) = match evaluate_typed(evaluator, &candidate.coordinates_angstrom, &mut forces) {
        Ok(evaluated) => (evaluated.energy, evaluated.terms),
        Err(failure) => {
            recorder.finish(None, slot_index, 0, None, Some(failure_observation(
                CandidateFailureKind::EvaluationFailed,
                failure.error.detail(),
            )));
            recorder.account_evaluator_calls(1);
            return (RefinementOutcome {
                evaluator_calls: 1,
                error: Some(failure.error),
                final_observation: None,
                last_valid_observation: None,
                stop_reason: Some("EvaluatorFailure"),
            }, None);
        }
    };
    let pre_id = recorder.begin(slot_index, &candidate.coordinates_angstrom);
    let policy = BacktrackingPolicy { max_steps: policy.max_steps.min(config.refinement_steps), ..policy };
    #[derive(Clone)]
    struct ProposalEvidence { base: Vec<Vec3>, proposed: Vec<Vec3>, valid: bool, translation: Vec3, rotation: Vec3, translation_proposed: Vec3, rotation_proposed: Vec3, translation_clipped: bool, rotation_clipped: bool }
    #[derive(Clone)]
    struct EvaluationEvidence { pose: Vec<Vec3>, forces: Vec<Vec3>, energy: Option<f64> }
    let proposals: RefCell<Vec<ProposalEvidence>> = RefCell::new(Vec::new());
    let evaluations: RefCell<Vec<EvaluationEvidence>> = RefCell::new(Vec::new());
    let captures_observation = recorder.captures_observation();
    let initial = EvaluatedState { pose: candidate.coordinates_angstrom.clone(), energy, data: (forces.clone(), initial_terms) };
    let result = match run_evaluated(
        initial,
        policy,
        |state, alpha| {
            let base = state.pose.clone();
            let mut proposed = state.pose.clone();
            match rigid_step_alpha(&mut proposed, &state.data.0, config, alpha) {
                Ok(step) => {
                    if captures_observation {
                        proposals.borrow_mut().push(ProposalEvidence { base, proposed: proposed.clone(), valid: true, translation: step.translation, rotation: step.rotation_vector, translation_proposed: step.translation_proposed, rotation_proposed: step.rotation_proposed, translation_clipped: step.translation_clipped, rotation_clipped: step.rotation_clipped });
                    }
                    Some(proposed)
                }
                Err(_) => {
                    if captures_observation {
                        proposals.borrow_mut().push(ProposalEvidence { base, proposed: proposed.clone(), valid: false, translation: Vec3::default(), rotation: Vec3::default(), translation_proposed: Vec3::default(), rotation_proposed: Vec3::default(), translation_clipped: false, rotation_clipped: false });
                    }
                    None
                }
            }
        },
        |pose| {
            let mut trial_forces = vec![Vec3::default(); pose.len()];
            let outcome = evaluate_typed(evaluator, pose, &mut trial_forces);
            match outcome {
                Ok(evaluated) => {
                    if captures_observation {
                        evaluations.borrow_mut().push(EvaluationEvidence { pose: pose.to_vec(), forces: trial_forces.clone(), energy: Some(evaluated.energy) });
                    }
                    Ok((evaluated.energy, (trial_forces, evaluated.terms)))
                }
                Err(failure) => {
                    if captures_observation {
                        evaluations.borrow_mut().push(EvaluationEvidence { pose: pose.to_vec(), forces: trial_forces.clone(), energy: None });
                    }
                    match failure.kind {
                        EvaluationFailureKind::EvaluatorFailure => Err(TrialFailure::Fatal(failure.error.detail().to_string())),
                        _ => Err(TrialFailure::Recoverable(failure.error.detail().to_string())),
                    }
                }
            }
        },
    ) {
        Ok(result) => result,
        Err(detail) => {
            recorder.finish(pre_id, slot_index, 0, None, Some(failure_observation(CandidateFailureKind::InvalidProposal, &detail)));
            return (RefinementOutcome {
                evaluator_calls: 1,
                error: Some(SearchError::new(SearchErrorCode::InvalidConfiguration, detail)),
                final_observation: None,
                last_valid_observation: if recorder.captures_observation() {
                    research_final_observation(&candidate.coordinates_angstrom, &forces, energy).ok()
                } else {
                    None
                },
                stop_reason: Some("InvalidConfiguration"),
            }, None);
        }
    };
    let proposals = proposals.into_inner();
    let evaluations = evaluations.into_inner();
    let mut p_index = 0usize;
    let mut e_index = 0usize;
    let mut evaluation_call_index = 1usize;
    let to_arr = |values: &[Vec3]| values.iter().map(|p| [p.x, p.y, p.z]).collect::<Vec<_>>();
    for trial in result.trials.iter() {
        let proposal = proposals.get(p_index).cloned();
        p_index += 1;
        let evaluation = if proposal.as_ref().map_or(false, |p| p.valid) {
            let value = evaluations.get(e_index).cloned();
            e_index += 1;
            if value.is_some() {
                evaluation_call_index += 1;
            }
            value
        } else { None };
        let evaluation_index = evaluation.as_ref().map(|_| evaluation_call_index);
        if recorder.captures_observation() {
            let force_vectors = evaluation
                .as_ref()
                .filter(|e| e.energy.is_some() && e.forces.iter().all(|f| f.x.is_finite() && f.y.is_finite() && f.z.is_finite()))
                .map(|e| to_arr(&e.forces));
            let force_mean = force_vectors.as_ref().and_then(|_| {
                let e = evaluation.as_ref()?;
                if e.forces.is_empty() { return None; }
                let inv = 1.0 / e.forces.len() as f64;
                let sum = e.forces.iter().fold(Vec3::default(), |acc, force| acc.plus(*force)).scale(inv);
                Some([sum.x, sum.y, sum.z])
            });
            recorder.trial(BacktrackingTrialObservation {
                candidate_run_id: slot_index as u32,
                evaluator_call_index: evaluation_index,
                slot_index,
                step_index: trial.step,
                trial_index: trial.trial,
                alpha: trial.alpha,
                energy_before: trial.energy_before,
                trial_energy: trial.energy,
                accepted: trial.accepted,
                rejection_reason: trial.rejection.clone(),
                base_coordinates: proposal.as_ref().map(|p| to_arr(&p.base)),
                trial_coordinates: proposal.as_ref().map(|p| to_arr(&p.proposed)),
                force_vectors,
                force_mean,
                translation: proposal.as_ref().map(|p| [p.translation.x, p.translation.y, p.translation.z]),
                rotation_vector: proposal.as_ref().map(|p| [p.rotation.x, p.rotation.y, p.rotation.z]),
                translation_proposed: proposal.as_ref().map(|p| [p.translation_proposed.x, p.translation_proposed.y, p.translation_proposed.z]),
                rotation_proposed: proposal.as_ref().map(|p| [p.rotation_proposed.x, p.rotation_proposed.y, p.rotation_proposed.z]),
                translation_clipped: proposal.as_ref().map(|p| p.translation_clipped),
                rotation_clipped: proposal.as_ref().map(|p| p.rotation_clipped),
            });
        }
    }
    let mut current_id = pre_id;
    for (step_index, pair) in result.accepted.windows(2).enumerate() {
        let accepted = &pair[1];
        let evaluation_id = recorder.evaluation(
            current_id,
            slot_index,
            step_index,
            EvaluationPhase::PreStep,
            Some(pair[0].energy),
            EvaluationOutcome::Success,
        );
        let proposed_id = recorder.proposal(slot_index, step_index, &accepted.pose);
        if let (Some(pre), Some(proposed), Some(evaluation)) = (current_id, proposed_id, evaluation_id) {
            let _ = recorder.step(RefinementStepObservation {
                slot_index,
                step_index,
                evaluation_id: Some(evaluation),
                decision: StepDecision::AcceptByObjective,
                pre_state_id: Some(pre),
                proposed_state_id: proposed_id,
                committed_state_id: Some(proposed),
                force_mean: None,
                torque_mean: None,
                translation: None,
                rotation_vector: None,
                error: None,
            });
        }
        current_id = proposed_id;
    }
    candidate.coordinates_angstrom = result.state.pose;
    candidate.energy_kcal_per_mol = result.state.energy;
    if config.export_energy_terms {
        candidate.energy_terms = result.state.data.1;
    }
    let final_ok = result.stop_reason != crate::backtracking::BacktrackingStopReason::EvaluatorFailure;
    let final_id = recorder.evaluation(
        current_id,
        slot_index,
        config.refinement_steps,
        EvaluationPhase::Final,
        final_ok.then_some(result.state.energy),
        if final_ok { EvaluationOutcome::Success } else { EvaluationOutcome::EvaluatorFailure },
    );
    recorder.finish(
        current_id,
        slot_index,
        config.refinement_steps,
        final_id,
        if final_ok { None } else { Some(failure_observation(CandidateFailureKind::EvaluationFailed, "backtracking ended with an evaluator failure")) },
    );
    recorder.account_evaluator_calls(result.evaluator_calls);
    let last_valid_observation = if recorder.captures_observation() {
        research_final_observation(
            &candidate.coordinates_angstrom,
            &result.state.data.0,
            result.state.energy,
        )
        .ok()
    } else {
        None
    };
    let final_ok = final_ok && result.error.is_none();
    let final_observation = final_ok.then(|| last_valid_observation.clone()).flatten();
    // The final state is the last accepted state. Reconstruct the evaluator
    // call that produced it from the trial log: invalid proposals consume no
    // call, every other trial does.
    let mut last_accepted_call = 1usize;
    for trial in &result.trials {
        if let Some(call) = trial.evaluator_call_index {
            if trial.accepted {
                last_accepted_call = call;
            }
        }
    }
    let final_evaluator_call_index =
        (result.stop_reason != crate::backtracking::BacktrackingStopReason::EvaluatorFailure)
            .then_some(last_accepted_call);
    (RefinementOutcome {
        evaluator_calls: result.evaluator_calls,
        error: result.error.map(|detail| SearchError::new(SearchErrorCode::Evaluator, detail)),
        final_observation,
        last_valid_observation,
        stop_reason: Some(match result.stop_reason {
            crate::backtracking::BacktrackingStopReason::StepBudget => "StepBudget",
            crate::backtracking::BacktrackingStopReason::TrialsExhausted => "TrialsExhausted",
            crate::backtracking::BacktrackingStopReason::EvaluatorFailure => "EvaluatorFailure",
        }),
    }, final_evaluator_call_index)
}

#[cfg(feature = "research-instrumentation")]
fn evaluation_outcome(kind: EvaluationFailureKind) -> EvaluationOutcome {
    match kind {
        EvaluationFailureKind::EvaluatorFailure => EvaluationOutcome::EvaluatorFailure,
        EvaluationFailureKind::NonFiniteEnergy => EvaluationOutcome::NonFiniteEnergy,
        EvaluationFailureKind::NonFiniteForce => EvaluationOutcome::NonFiniteForce,
    }
}

#[cfg(feature = "research-instrumentation")]
fn evaluate_typed<E: EnergyForceEvaluator>(
    evaluator: &mut E,
    coordinates: &[Vec3],
    forces: &mut [Vec3],
) -> Result<EvaluatedEnergy, TypedEvaluationError> {
    forces.fill(Vec3::default());
    let energy = evaluator
        .energy_and_forces(coordinates, forces)
        .map_err(|error| {
            evaluation_failure(
                SearchError::new(SearchErrorCode::Evaluator, error.to_string()),
                EvaluationFailureKind::EvaluatorFailure,
            )
        })?;
    if !energy.is_finite() {
        return Err(evaluation_failure(
            SearchError::new(
                SearchErrorCode::NonFiniteEvaluation,
                "energy evaluator returned a non-finite energy",
            ),
            EvaluationFailureKind::NonFiniteEnergy,
        ));
    }
    for (atom_index, force) in forces.iter().enumerate() {
        if !force.is_finite() {
            return Err(evaluation_failure(
                SearchError::new(
                    SearchErrorCode::NonFiniteEvaluation,
                    format!("energy evaluator returned a non-finite force at atom {atom_index}"),
                ),
                EvaluationFailureKind::NonFiniteForce,
            ));
        }
    }
    let terms = evaluator.take_energy_terms().filter(|terms| {
        terms.shape.is_finite()
            && terms.lj.is_finite()
            && terms.coulomb.is_finite()
            && terms.lj_repulsion.is_finite()
            && terms.lj_attraction.is_finite()
            && (terms.total() - energy).abs() <= 1.0e-9 * (1.0 + energy.abs())
    });
    Ok(EvaluatedEnergy { energy, terms })
}

#[allow(dead_code)]
fn evaluate<E: EnergyForceEvaluator>(
    evaluator: &mut E,
    coordinates: &[Vec3],
    forces: &mut [Vec3],
) -> Result<f64, SearchError> {
    forces.fill(Vec3::default());
    let energy = evaluator
        .energy_and_forces(coordinates, forces)
        .map_err(|error| SearchError::new(SearchErrorCode::Evaluator, error.to_string()))?;
    if !energy.is_finite() {
        return Err(SearchError::new(
            SearchErrorCode::NonFiniteEvaluation,
            "energy evaluator returned a non-finite energy",
        ));
    }
    for (atom_index, force) in forces.iter().enumerate() {
        if !force.is_finite() {
            return Err(SearchError::new(
                SearchErrorCode::NonFiniteEvaluation,
                format!("energy evaluator returned a non-finite force at atom {atom_index}"),
            ));
        }
    }
    Ok(energy)
}

#[cfg_attr(not(feature = "research-instrumentation"), allow(dead_code))]
pub(crate) struct RigidStep {
    pub translation: Vec3,
    pub rotation_vector: Vec3,
    pub translation_proposed: Vec3,
    pub rotation_proposed: Vec3,
    pub translation_clipped: bool,
    pub rotation_clipped: bool,
    pub force_mean: Vec3,
    pub torque_mean: Vec3,
}

fn rigid_step(
    coordinates: &mut [Vec3],
    forces: &[Vec3],
    config: &SearchConfig,
) -> Result<RigidStep, SearchError> {
    rigid_step_alpha(coordinates, forces, config, 1.0)
}

fn rigid_step_alpha(
    coordinates: &mut [Vec3],
    forces: &[Vec3],
    config: &SearchConfig,
    alpha: f64,
) -> Result<RigidStep, SearchError> {
    let center = centroid(coordinates);
    let inverse_count = 1.0 / coordinates.len() as f64;
    let force_mean = forces
        .iter()
        .copied()
        .fold(Vec3::default(), Vec3::plus)
        .scale(inverse_count);
    let torque_mean = coordinates
        .iter()
        .zip(forces)
        .map(|(position, force)| position.minus(center).cross(*force))
        .fold(Vec3::default(), Vec3::plus)
        .scale(inverse_count);
    if !force_mean.is_finite() || !torque_mean.is_finite() {
        return Err(SearchError::new(
            SearchErrorCode::NonFiniteEvaluation,
            "rigid force or torque accumulation overflowed",
        ));
    }
    let translation_proposed = force_mean.scale(config.translation_step_angstrom2_per_kcal);
    let rotation_proposed = torque_mean.scale(config.rotation_step_per_torque);
    let translation_clipped = translation_proposed.norm() > config.maximum_translation_step_angstrom;
    let rotation_clipped = rotation_proposed.norm() > config.maximum_rotation_step_radians;
    let translation = clamp_norm(translation_proposed, config.maximum_translation_step_angstrom).scale(alpha);
    let rotation_vector = clamp_norm(rotation_proposed, config.maximum_rotation_step_radians).scale(alpha);
    if !translation.is_finite() || !rotation_vector.is_finite() {
        return Err(SearchError::new(
            SearchErrorCode::NonFiniteEvaluation,
            "rigid refinement step overflowed",
        ));
    }
    let rotation = Quaternion::from_rotation_vector(rotation_vector).map_err(|error| {
        SearchError::new(SearchErrorCode::NonFiniteEvaluation, error.to_string())
    })?;
    for coordinate in coordinates {
        *coordinate = rotation
            .rotate(coordinate.minus(center))
            .plus(center)
            .plus(translation);
        if !coordinate.is_finite() {
            return Err(SearchError::new(
                SearchErrorCode::NonFiniteEvaluation,
                "local rigid refinement produced a non-finite coordinate",
            ));
        }
    }
    Ok(RigidStep { translation, rotation_vector, translation_proposed, rotation_proposed, translation_clipped, rotation_clipped, force_mean, torque_mean })
}

/// Research-only before/after coordinates of one refinement call. The trace
/// wraps [`refine_candidate`] without changing its arithmetic or evaluator
/// call count; the pre-image is the candidate position before the first rigid
/// step and the post-image is the position after the final evaluation.
#[cfg(feature = "research-instrumentation")]
#[derive(Clone, Debug)]
pub(crate) struct RefinementTrace {
    pub pre_coordinates_angstrom: Vec<Vec3>,
    pub post_coordinates_angstrom: Vec<Vec3>,
    pub evaluator_calls: usize,
    pub error: Option<SearchError>,
}

#[cfg(feature = "research-instrumentation")]
pub(crate) fn refine_with_trace<E: EnergyForceEvaluator>(
    candidate: &mut Candidate,
    config: &SearchConfig,
    evaluator: &mut E,
) -> RefinementTrace {
    let pre_coordinates_angstrom = candidate.coordinates_angstrom.clone();
    let outcome = refine_candidate(candidate, config, evaluator);
    RefinementTrace {
        pre_coordinates_angstrom,
        post_coordinates_angstrom: candidate.coordinates_angstrom.clone(),
        evaluator_calls: outcome.evaluator_calls,
        error: outcome.error,
    }
}

/// Research-only refinement observation. Exposed only with the
/// `research-instrumentation` feature; the default build has no such type.
#[cfg(feature = "research-instrumentation")]
#[derive(Clone, Debug, PartialEq)]
pub struct ResearchRefinementTrace {
    pub pre_coordinates_angstrom: Vec<[f64; 3]>,
    pub post_coordinates_angstrom: Vec<[f64; 3]>,
    pub evaluator_calls: usize,
    /// Identity mapping: output atom order equals input atom order.
    pub atom_mapping: Vec<usize>,
    pub energy_kcal_per_mol: Option<f64>,
    pub error: Option<String>,
}

/// Run production refinement with the trace wrapper and return the observed
/// pre/post coordinates from the same evaluation calls. No extra evaluator
/// call is made beyond those the production refinement performs.
#[cfg(feature = "research-instrumentation")]
pub fn research_refine_trace(
    input: &crate::model::SearchInput,
    config: &SearchConfig,
    start_positions: &[Vec3],
) -> Result<ResearchRefinementTrace, SearchError> {
    use crate::model::{AnchorId, CandidateKey, PlacementMode, SurfaceId};
    use crate::short_range::{ShortRangeConfig, ShortRangeEvaluator};

    if start_positions.len() != input.ligand_atoms.len() {
        return Err(SearchError::new(
            crate::SearchErrorCode::InvalidConfiguration,
            "start_positions length must match ligand atom count",
        ));
    }
    let mut evaluator = ShortRangeEvaluator::from_input(input, ShortRangeConfig::default())?;
    let mut candidate = Candidate {
        slot_index: 0,
        key: CandidateKey {
            orientation_index: 0,
            primary_surface_id: SurfaceId(1),
            primary_ligand_anchor_id: AnchorId(1),
            secondary_surface_id: None,
            secondary_ligand_anchor_id: None,
        },
        placement_mode: PlacementMode::SingleAnchorFallback,
        coordinates_angstrom: start_positions.to_vec(),
        anchor_alignment_cosine: 1.0,
        anchor_fit_rmsd_angstrom: 0.0,
        coarse_score: 0.0,
        detailed_score: 0.0,
        energy_kcal_per_mol: f64::INFINITY,
        minimum_receptor_gap_angstrom: None,
        #[cfg(feature = "research-instrumentation")]
        energy_terms: None,
    };
    let trace = refine_with_trace(&mut candidate, config, &mut evaluator);
    let to_arrays = |positions: &[Vec3]| {
        positions
            .iter()
            .map(|p| [p.x, p.y, p.z])
            .collect::<Vec<[f64; 3]>>()
    };
    Ok(ResearchRefinementTrace {
        pre_coordinates_angstrom: to_arrays(&trace.pre_coordinates_angstrom),
        post_coordinates_angstrom: to_arrays(&candidate.coordinates_angstrom),
        evaluator_calls: trace.evaluator_calls,
        atom_mapping: (0..start_positions.len()).collect(),
        energy_kcal_per_mol: candidate
            .energy_kcal_per_mol
            .is_finite()
            .then_some(candidate.energy_kcal_per_mol),
        error: trace.error.map(|error| format!("{error:?}")),
    })
}

/// Research-only recorded refinement trajectory. Reuses the production
/// refinement loop through `refine_candidate_recorded`; no extra evaluator
/// calls, no arithmetic change. Exposed only with `research-instrumentation`.
#[cfg(feature = "research-instrumentation")]
#[derive(Clone, Debug, PartialEq)]
pub struct ResearchRefinementTrajectory {
    pub trajectory_json: String,
    pub evaluator_calls: usize,
    pub energy_kcal_per_mol: Option<f64>,
    pub error: Option<String>,
    pub final_observation: Option<ResearchFinalObservation>,
    pub last_valid_observation: Option<ResearchFinalObservation>,
    pub final_evaluator_call_index: Option<usize>,
    pub stop_reason: Option<String>,
}

#[cfg(feature = "research-instrumentation")]
pub fn research_refine_trajectory(
    input: &crate::model::SearchInput,
    config: &SearchConfig,
    start_positions: &[Vec3],
    identity: &crate::trajectory::TrajectoryIdentity,
    mapping: &crate::trajectory::TrajectoryAtomMapping,
) -> Result<ResearchRefinementTrajectory, SearchError> {
    use crate::model::{AnchorId, CandidateKey, PlacementMode, SurfaceId};
    use crate::short_range::{ShortRangeConfig, ShortRangeEvaluator};

    if start_positions.len() != input.ligand_atoms.len() {
        return Err(SearchError::new(
            crate::SearchErrorCode::InvalidConfiguration,
            "start_positions length must match ligand atom count",
        ));
    }
    let mut evaluator = ShortRangeEvaluator::from_input(input, ShortRangeConfig::default())?;
    let mut candidate = Candidate {
        slot_index: 0,
        key: CandidateKey {
            orientation_index: 0,
            primary_surface_id: SurfaceId(1),
            primary_ligand_anchor_id: AnchorId(1),
            secondary_surface_id: None,
            secondary_ligand_anchor_id: None,
        },
        placement_mode: PlacementMode::SingleAnchorFallback,
        coordinates_angstrom: start_positions.to_vec(),
        anchor_alignment_cosine: 1.0,
        anchor_fit_rmsd_angstrom: 0.0,
        coarse_score: 0.0,
        detailed_score: 0.0,
        energy_kcal_per_mol: f64::INFINITY,
        minimum_receptor_gap_angstrom: None,
        #[cfg(feature = "research-instrumentation")]
        energy_terms: None,
    };
    let mut trajectory = crate::trajectory::Trajectory::default();
    let outcome = refine_candidate_recorded(&mut candidate, config, &mut evaluator, &mut trajectory);
    let trajectory_json = trajectory.to_json(identity, mapping)?;
    let final_evaluator_call_index = outcome
        .error
        .is_none()
        .then_some(outcome.evaluator_calls);
    Ok(ResearchRefinementTrajectory {
        trajectory_json,
        evaluator_calls: outcome.evaluator_calls,
        energy_kcal_per_mol: candidate
            .energy_kcal_per_mol
            .is_finite()
            .then_some(candidate.energy_kcal_per_mol),
        error: outcome.error.map(|error| format!("{error:?}")),
        final_observation: outcome.final_observation,
        last_valid_observation: outcome.last_valid_observation,
        final_evaluator_call_index,
        stop_reason: outcome.stop_reason.map(str::to_owned),
    })
}

#[cfg(feature = "research-instrumentation")]
#[derive(Clone, Debug, PartialEq)]
pub struct ResearchBacktrackingTrajectory {
    pub trajectory_json: String,
    pub evaluator_calls: usize,
    pub energy_kcal_per_mol: Option<f64>,
    pub error: Option<String>,
    pub final_observation: Option<ResearchFinalObservation>,
    pub last_valid_observation: Option<ResearchFinalObservation>,
    pub final_evaluator_call_index: Option<usize>,
    pub stop_reason: Option<String>,
}

/// Single source for the executed research backtracking policy.
#[cfg(feature = "research-instrumentation")]
#[must_use]
pub fn research_backtracking_policy_identity(config: &SearchConfig) -> (f64, f64, usize, usize) {
    (1.0, 0.5, 4, config.refinement_steps)
}

/// Research-only bounded-backtracking refinement entry point.
///
/// Uses the existing policy core in `backtracking.rs`; no acceptance logic is
/// reimplemented here. The policy is fixed by the O15 design: alpha starts at
/// 1.0 and is halved up to four trials per outer step.
#[cfg(feature = "research-instrumentation")]
pub fn research_refine_backtracking(
    input: &crate::model::SearchInput,
    config: &SearchConfig,
    start_positions: &[Vec3],
    identity: &crate::trajectory::TrajectoryIdentity,
    mapping: &crate::trajectory::TrajectoryAtomMapping,
) -> Result<ResearchBacktrackingTrajectory, SearchError> {
    use crate::backtracking::BacktrackingPolicy;
    use crate::model::{AnchorId, CandidateKey, PlacementMode, SurfaceId};
    use crate::short_range::{ShortRangeConfig, ShortRangeEvaluator};

    if start_positions.len() != input.ligand_atoms.len() {
        return Err(SearchError::new(
            crate::SearchErrorCode::InvalidConfiguration,
            "start_positions length must match ligand atom count",
        ));
    }
    let mut evaluator = ShortRangeEvaluator::from_input(input, ShortRangeConfig::default())?;
    let mut candidate = Candidate {
        slot_index: 0,
        key: CandidateKey {
            orientation_index: 0,
            primary_surface_id: SurfaceId(1),
            primary_ligand_anchor_id: AnchorId(1),
            secondary_surface_id: None,
            secondary_ligand_anchor_id: None,
        },
        placement_mode: PlacementMode::SingleAnchorFallback,
        coordinates_angstrom: start_positions.to_vec(),
        anchor_alignment_cosine: 1.0,
        anchor_fit_rmsd_angstrom: 0.0,
        coarse_score: 0.0,
        detailed_score: 0.0,
        energy_kcal_per_mol: f64::INFINITY,
        minimum_receptor_gap_angstrom: None,
        #[cfg(feature = "research-instrumentation")]
        energy_terms: None,
    };
    let (initial_alpha, backtracking_factor, max_trials_per_step, max_steps) =
        research_backtracking_policy_identity(config);
    let policy = BacktrackingPolicy {
        initial_alpha,
        backtracking_factor,
        max_trials_per_step,
        max_steps,
    };
    let mut trajectory = crate::trajectory::Trajectory::default();
    let (outcome, final_evaluator_call_index) = refine_candidate_backtracking_recorded_with_index(
        &mut candidate,
        config,
        &mut evaluator,
        policy,
        &mut trajectory,
    );
    let trajectory_json = trajectory.to_json(identity, mapping)?;
    Ok(ResearchBacktrackingTrajectory {
        trajectory_json,
        evaluator_calls: outcome.evaluator_calls,
        energy_kcal_per_mol: candidate
            .energy_kcal_per_mol
            .is_finite()
            .then_some(candidate.energy_kcal_per_mol),
        error: outcome.error.map(|error| format!("{error:?}")),
        final_observation: outcome.final_observation,
        last_valid_observation: outcome.last_valid_observation,
        final_evaluator_call_index,
        stop_reason: outcome.stop_reason.map(str::to_owned),
    })
}

#[cfg(all(test, feature = "research-instrumentation"))]
mod instrumentation_equivalence {
    use super::*;
    use crate::geometry::Vec3;
    use crate::error::EvaluationError;
    use crate::model::{AnchorId, CandidateKey, PlacementMode, SurfaceId};
    use crate::surface::Candidate;

    #[test]
    fn final_observation_uses_vector_means_and_centroid_torque() {
        let coordinates = [Vec3::new(0.0, 0.0, 0.0), Vec3::new(2.0, 0.0, 0.0)];
        let forces = [Vec3::new(1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let observation = research_final_observation(&coordinates, &forces, -3.5)
            .expect("finite observation");
        assert_eq!(observation.centroid, [1.0, 0.0, 0.0]);
        assert_eq!(observation.force_mean, [1.0, 0.0, 0.0]);
        assert_eq!(observation.torque_mean, [0.0, 0.0, 0.0]);
        assert_eq!(observation.energy_kcal_per_mol, -3.5);
        assert_eq!(observation.force_vectors.len(), 2);
    }

    #[test]
    fn observation_rejects_empty_mismatched_and_non_finite_inputs() {
        assert!(research_final_observation(&[], &[], 0.0).is_err());
        assert!(research_final_observation(
            &[Vec3::new(0.0, 0.0, 0.0)],
            &[],
            0.0
        )
        .is_err());
        assert!(research_final_observation(
            &[Vec3::new(f64::NAN, 0.0, 0.0)],
            &[Vec3::new(0.0, 0.0, 0.0)],
            0.0
        )
        .is_err());
        assert!(research_final_observation(
            &[Vec3::new(0.0, 0.0, 0.0)],
            &[Vec3::new(f64::INFINITY, 0.0, 0.0)],
            0.0
        )
        .is_err());
        assert!(research_final_observation(
            &[Vec3::new(0.0, 0.0, 0.0)],
            &[Vec3::new(0.0, 0.0, 0.0)],
            f64::NAN
        )
        .is_err());
    }

    #[test]
    fn zero_step_baseline_returns_final_observation_and_step_budget() {
        let config = SearchConfig {
            refinement_steps: 0,
            ..SearchConfig::default()
        };
        let mut subject = candidate();
        let mut recorder = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut subject, &config, &mut quadratic, &mut recorder);
        assert!(outcome.error.is_none());
        assert_eq!(outcome.stop_reason, Some("StepBudget"));
        assert_eq!(outcome.evaluator_calls, 1);
        assert!(outcome.final_observation.is_some());
        assert_eq!(
            outcome.final_observation.as_ref().unwrap().coordinates_angstrom.len(),
            3
        );
    }

    #[test]
    fn fatal_initial_evaluation_has_no_observation() {
        let config = config();
        let mut subject = candidate();
        let mut recorder = crate::trajectory::NoopRecorder;
        let mut evaluator = |_: &[Vec3], _: &mut [Vec3]| -> Result<f64, EvaluationError> {
            Err(EvaluationError::new("fatal evaluator failure"))
        };
        let outcome = refine_candidate_recorded(&mut subject, &config, &mut evaluator, &mut recorder);
        assert!(outcome.error.is_some());
        assert_eq!(outcome.stop_reason, Some("EvaluatorFailure"));
        assert!(outcome.final_observation.is_none());
        assert!(outcome.last_valid_observation.is_none());
    }

    #[test]
    fn fatal_trial_keeps_last_valid_but_clears_final_observation() {
        let config = SearchConfig {
            refinement_steps: 1,
            ..SearchConfig::default()
        };
        let policy = crate::backtracking::BacktrackingPolicy {
            initial_alpha: 1.0,
            backtracking_factor: 0.5,
            max_trials_per_step: 4,
            max_steps: 1,
        };
        let mut subject = candidate();
        let mut recorder = crate::trajectory::Trajectory::default();
        let mut calls = 0usize;
        let mut evaluator = |positions: &[Vec3], forces: &mut [Vec3]| {
            calls += 1;
            if calls >= 2 {
                Err(EvaluationError::new("fatal trial failure"))
            } else {
                quadratic(positions, forces)
            }
        };
        let outcome = refine_candidate_backtracking_recorded(
            &mut subject,
            &config,
            &mut evaluator,
            policy,
            &mut recorder,
        );
        assert!(outcome.error.is_some());
        assert_eq!(outcome.stop_reason, Some("EvaluatorFailure"));
        assert!(outcome.final_observation.is_none());
        assert!(outcome.last_valid_observation.is_some());
    }

    fn candidate() -> Candidate {
        Candidate {
            slot_index: 0,
            key: CandidateKey {
                orientation_index: 0,
                primary_surface_id: SurfaceId(1),
                primary_ligand_anchor_id: AnchorId(1),
                secondary_surface_id: None,
                secondary_ligand_anchor_id: None,
            },
            placement_mode: PlacementMode::SingleAnchorFallback,
            coordinates_angstrom: vec![
                Vec3::new(0.4, -0.3, 0.2),
                Vec3::new(-0.5, 0.6, -0.1),
                Vec3::new(0.1, 0.2, 0.7),
            ],
            anchor_alignment_cosine: 1.0,
            anchor_fit_rmsd_angstrom: 0.0,
            coarse_score: 0.0,
            detailed_score: 0.0,
            energy_kcal_per_mol: f64::INFINITY,
            minimum_receptor_gap_angstrom: None,
            #[cfg(feature = "research-instrumentation")]
            energy_terms: None,
        }
    }

    fn quadratic(
        positions: &[Vec3],
        forces: &mut [Vec3],
    ) -> Result<f64, EvaluationError> {
        let mut energy = 0.0_f64;
        for (index, position) in positions.iter().enumerate() {
            energy += position.norm_squared();
            forces[index] = position.scale(-2.0);
        }
        Ok(energy)
    }

    fn config() -> SearchConfig {
        SearchConfig {
            refinement_steps: 4,
            ..SearchConfig::default()
        }
    }

    #[test]
    fn trace_matches_plain_refinement_for_zero_one_four_and_twelve_steps() {
        for steps in [0usize, 1, 4, 12] {
            let config = SearchConfig {
                refinement_steps: steps,
                ..SearchConfig::default()
            };
            let mut plain = candidate();
            let outcome = refine_candidate(&mut plain, &config, &mut quadratic);
            assert!(outcome.error.is_none());

            let mut traced = candidate();
            let trace = refine_with_trace(&mut traced, &config, &mut quadratic);
            assert!(trace.error.is_none());

            assert_eq!(trace.evaluator_calls, outcome.evaluator_calls);
            assert_eq!(
                trace.evaluator_calls,
                steps + 1,
                "one pre-step evaluation plus one per refinement step"
            );
            assert_eq!(trace.post_coordinates_angstrom, traced.coordinates_angstrom);
            assert_eq!(plain.coordinates_angstrom.len(), traced.coordinates_angstrom.len());
            for (plain_atom, traced_atom) in plain
                .coordinates_angstrom
                .iter()
                .zip(&traced.coordinates_angstrom)
            {
                assert_eq!(plain_atom.x.to_bits(), traced_atom.x.to_bits());
                assert_eq!(plain_atom.y.to_bits(), traced_atom.y.to_bits());
                assert_eq!(plain_atom.z.to_bits(), traced_atom.z.to_bits());
            }
            assert_eq!(
                plain.energy_kcal_per_mol.to_bits(),
                traced.energy_kcal_per_mol.to_bits()
            );
        }
    }

    #[test]
    fn backtracking_refinement_is_monotone_and_bounded() {
        use crate::backtracking::BacktrackingPolicy;
        let config = SearchConfig { refinement_steps: 4, ..SearchConfig::default() };
        let policy = BacktrackingPolicy::default();
        let mut candidate = candidate();
        candidate.coordinates_angstrom = vec![Vec3::new(10.0, 0.0, 0.0)];
        candidate.energy_kcal_per_mol = f64::INFINITY;
        let initial = 100.0;
        let outcome = refine_candidate_backtracking(&mut candidate, &config, &mut quadratic, policy);
        assert!(outcome.error.is_none());
        assert!(outcome.evaluator_calls <= policy.maximum_evaluator_calls());
        assert!(candidate.energy_kcal_per_mol <= initial);
        assert!(candidate.coordinates_angstrom[0].x < 10.0);
    }

    #[test]
    fn backtracking_refinement_preserves_pose_when_all_trials_worsen() {
        use crate::backtracking::BacktrackingPolicy;
        fn uphill(positions: &[Vec3], forces: &mut [Vec3]) -> Result<f64, EvaluationError> {
            forces.fill(Vec3::new(1.0, 0.0, 0.0));
            Ok(positions.iter().map(|p| p.x).sum())
        }
        let config = SearchConfig { refinement_steps: 4, ..SearchConfig::default() };
        let policy = BacktrackingPolicy::default();
        let mut candidate = candidate();
        candidate.coordinates_angstrom = vec![Vec3::new(0.0, 0.0, 0.0)];
        candidate.energy_kcal_per_mol = 0.0;
        let outcome = refine_candidate_backtracking(&mut candidate, &config, &mut uphill, policy);
        assert!(outcome.error.is_none());
        assert_eq!(candidate.coordinates_angstrom[0].x.to_bits(), 0.0_f64.to_bits());
        assert_eq!(candidate.energy_kcal_per_mol.to_bits(), 0.0_f64.to_bits());
    }

    #[test]
    fn backtracking_recorded_adapter_emits_trials_and_accepted_states() {
        use crate::backtracking::BacktrackingPolicy;
        use crate::trajectory::Trajectory;
        let config = SearchConfig { refinement_steps: 3, ..SearchConfig::default() };
        let policy = BacktrackingPolicy::default();
        let mut candidate = candidate();
        candidate.coordinates_angstrom = vec![Vec3::new(10.0, 0.0, 0.0)];
        let mut trajectory = Trajectory::default();
        let outcome = refine_candidate_backtracking_recorded(&mut candidate, &config, &mut quadratic, policy, &mut trajectory);
        assert!(outcome.error.is_none());
        assert!(!trajectory.trials.is_empty());
        assert_eq!(trajectory.states.len(), 1 + trajectory.steps.len());
        assert!(trajectory.states.len() > 1);
        for trial in &trajectory.trials {
            let base = trial.base_coordinates.as_ref().expect("P1 base coordinates");
            let posed = trial.trial_coordinates.as_ref().expect("P1 trial coordinates");
            let forces = trial.force_vectors.as_ref().expect("P1 force vectors");
            assert_eq!(base.len(), 1);
            assert_eq!(posed.len(), 1);
            assert_eq!(forces.len(), 1);
            assert!(trial.force_mean.expect("force mean")[0].is_finite());
            assert!(trial.translation.expect("translation")[0].is_finite());
            assert!(trial.rotation_vector.expect("rotation")[0].is_finite());
        }
        let identity = crate::trajectory::TrajectoryIdentity { search_input_sha256: Some("00".into()), search_config_sha256: Some("00".into()), evaluator_config_sha256: Some("00".into()), candidate_universe_sha256: Some("00".into()), source_manifest_sha256: Some("00".into()), production_receipt_sha256: Some("00".into()) };
        let mapping = crate::trajectory::TrajectoryAtomMapping { atom_count: 1, heavy_atom_indices: vec![0] };
        let json = trajectory.to_json(&identity, &mapping).expect("P1 trajectory serializes");
        assert!(json.contains("\"trial_coordinates\""));
        assert!(json.contains("\"force_vectors\""));
        assert!(json.contains("\"rotation_vector\""));
        println!("P1_SAMPLE:{json}");
    }

    #[test]
    fn backtracking_recorded_adapter_emits_rejected_trial_sample() {
        use crate::backtracking::BacktrackingPolicy;
        use crate::trajectory::{Trajectory, TrajectoryAtomMapping, TrajectoryIdentity};
        fn uphill(positions: &[Vec3], forces: &mut [Vec3]) -> Result<f64, EvaluationError> {
            forces.fill(Vec3::new(1.0, 0.0, 0.0));
            Ok(positions.iter().map(|p| p.x).sum())
        }
        let config = SearchConfig { refinement_steps: 1, ..SearchConfig::default() };
        let policy = BacktrackingPolicy::default();
        let mut candidate = candidate();
        candidate.coordinates_angstrom = vec![Vec3::new(0.0, 0.0, 0.0)];
        let mut trajectory = Trajectory::default();
        let outcome = refine_candidate_backtracking_recorded(&mut candidate, &config, &mut uphill, policy, &mut trajectory);
        assert!(outcome.error.is_none());
        assert!(trajectory.trials.iter().any(|t| !t.accepted));
        let identity = TrajectoryIdentity { search_input_sha256: Some("00".into()), search_config_sha256: Some("00".into()), evaluator_config_sha256: Some("00".into()), candidate_universe_sha256: Some("00".into()), source_manifest_sha256: Some("00".into()), production_receipt_sha256: Some("00".into()) };
        let mapping = TrajectoryAtomMapping { atom_count: 1, heavy_atom_indices: vec![0] };
        println!("P1_REJECTED_SAMPLE:{}", trajectory.to_json(&identity, &mapping).expect("serialize"));
    }

    #[test]
    fn trajectory_matches_plain_refinement_and_call_count() {
        let config = config();
        let mut plain = candidate();
        let plain_outcome = refine_candidate(&mut plain, &config, &mut quadratic);
        let mut traced = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        let traced_outcome = refine_candidate_recorded(&mut traced, &config, &mut quadratic, &mut trajectory);
        assert_eq!(plain_outcome.evaluator_calls, traced_outcome.evaluator_calls);
        assert_eq!(plain_outcome.evaluator_calls, config.refinement_steps + 1);
        assert_eq!(plain.coordinates_angstrom, traced.coordinates_angstrom);
        assert_eq!(plain.energy_kcal_per_mol, traced.energy_kcal_per_mol);
        assert_eq!(trajectory.steps.len(), config.refinement_steps);
        assert_eq!(trajectory.evaluations.len(), config.refinement_steps + 1);
        assert_eq!(trajectory.events.len(), 4 * config.refinement_steps + 4);
        assert!(trajectory.is_complete());
        assert!(!trajectory.is_truncated());
    }

    #[test]
    fn trajectory_records_event_contract_and_unconditional_decision() {
        let config = config();
        let mut candidate = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut candidate, &config, &mut quadratic, &mut trajectory);
        assert!(outcome.error.is_none());
        let kinds: Vec<_> = trajectory.events.iter().map(|event| event.kind).collect();
        assert_eq!(kinds.first(), Some(&crate::trajectory::TrajectoryEventKind::RunStart));
        assert_eq!(kinds.get(1), Some(&crate::trajectory::TrajectoryEventKind::InitialState));
        assert_eq!(kinds.last(), Some(&crate::trajectory::TrajectoryEventKind::RunEnd));
        assert!(kinds.contains(&crate::trajectory::TrajectoryEventKind::Evaluation));
        assert!(kinds.contains(&crate::trajectory::TrajectoryEventKind::Proposal));
        assert!(kinds.contains(&crate::trajectory::TrajectoryEventKind::Decision));
        assert!(kinds.contains(&crate::trajectory::TrajectoryEventKind::StateCommit));
        assert!(trajectory.steps.iter().all(|step| step.decision == crate::trajectory::StepDecision::CommitUnconditional));
        assert!(trajectory.steps.iter().all(|step| step.evaluation_id.is_some()));
        assert!(trajectory.steps.iter().all(|step| step.committed_state_id == step.proposed_state_id));
    }

    #[test]
    fn trajectory_attributes_each_energy_to_its_evaluated_state() {
        let config = config();
        let mut candidate = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut candidate, &config, &mut quadratic, &mut trajectory);
        assert!(outcome.error.is_none());
        for evaluation in &trajectory.evaluations {
            let state_id = evaluation.evaluated_state_id.expect("evaluated state");
            let state = &trajectory.states[state_id as usize];
            let expected: f64 = state
                .coordinates_angstrom
                .iter()
                .map(|p| p[0] * p[0] + p[1] * p[1] + p[2] * p[2])
                .sum();
            assert_eq!(evaluation.energy_kcal_per_mol, Some(expected));
            assert_eq!(evaluation.outcome, crate::trajectory::EvaluationOutcome::Success);
        }
        assert_eq!(
            trajectory.evaluations.last().unwrap().phase,
            crate::trajectory::EvaluationPhase::Final
        );
    }

    #[test]
    fn trajectory_failure_records_candidate_failure_without_truncation() {
        let config = config();
        let mut candidate = candidate();
        let mut calls = 0usize;
        let mut failing = |positions: &[Vec3], forces: &mut [Vec3]| {
            calls += 1;
            if calls == 2 {
                return Err(EvaluationError::new("synthetic evaluator failure"));
            }
            quadratic(positions, forces)
        };
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut candidate, &config, &mut failing, &mut trajectory);
        assert!(outcome.error.is_some());
        assert_eq!(trajectory.actual_evaluator_calls, 2);
        assert_eq!(trajectory.evaluations.len(), 2);
        assert_eq!(trajectory.evaluations.last().unwrap().outcome, crate::trajectory::EvaluationOutcome::EvaluatorFailure);
        assert!(!trajectory.events.iter().any(|event| event.kind == crate::trajectory::TrajectoryEventKind::TraceError));
        assert_eq!(trajectory.events.last().unwrap().kind, crate::trajectory::TrajectoryEventKind::RunEnd);
        assert_eq!(trajectory.candidate_runs[0].status, crate::trajectory::CandidateRunStatus::EvaluationFailed);
    }

    #[test]
    fn trajectory_force_and_torque_are_arithmetic_means_not_sums() {
        let config = SearchConfig { refinement_steps: 1, ..SearchConfig::default() };
        let mut candidate = candidate();
        candidate.coordinates_angstrom = vec![Vec3::new(-1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let mut evaluator = |_positions: &[Vec3], forces: &mut [Vec3]| {
            forces[0] = Vec3::new(2.0, 0.0, 0.0);
            forces[1] = Vec3::new(0.0, 4.0, 0.0);
            Ok(0.0)
        };
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut candidate, &config, &mut evaluator, &mut trajectory);
        assert!(outcome.error.is_none());
        let step = &trajectory.steps[0];
        assert_eq!(step.force_mean, Some([1.0, 2.0, 0.0]));
        assert_eq!(step.torque_mean.map(|value| [value[0], value[1], value[2]]), Some([0.0, 0.0, 2.0]));
    }

    #[test]
    fn trajectory_zero_step_records_initial_and_final_only() {
        let config = SearchConfig { refinement_steps: 0, ..SearchConfig::default() };
        let mut candidate = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut candidate, &config, &mut quadratic, &mut trajectory);
        assert!(outcome.error.is_none());
        assert_eq!(outcome.evaluator_calls, 1);
        assert!(trajectory.steps.is_empty());
        assert_eq!(trajectory.states.len(), 1);
        assert_eq!(trajectory.evaluations.len(), 1);
        assert_eq!(trajectory.evaluations[0].phase, crate::trajectory::EvaluationPhase::Final);
        assert_eq!(trajectory.events.len(), 4);
        assert!(trajectory.is_complete());
    }

    #[test]
    fn trajectory_truncates_at_state_cap_without_changing_refinement() {
        let config = SearchConfig { refinement_steps: 600, ..SearchConfig::default() };
        let mut plain_inputs: Vec<Vec<(u64, u64, u64)>> = Vec::new();
        let mut plain_eval = |positions: &[Vec3], forces: &mut [Vec3]| {
            plain_inputs.push(positions.iter().map(|p| (p.x.to_bits(), p.y.to_bits(), p.z.to_bits())).collect());
            quadratic(positions, forces)
        };
        let mut plain = candidate();
        let plain_outcome = refine_candidate(&mut plain, &config, &mut plain_eval);
        let mut traced_inputs: Vec<Vec<(u64, u64, u64)>> = Vec::new();
        let mut traced_eval = |positions: &[Vec3], forces: &mut [Vec3]| {
            traced_inputs.push(positions.iter().map(|p| (p.x.to_bits(), p.y.to_bits(), p.z.to_bits())).collect());
            quadratic(positions, forces)
        };
        let mut traced = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        trajectory.test_memory_limit = Some(1024);
        let traced_outcome = refine_candidate_recorded(&mut traced, &config, &mut traced_eval, &mut trajectory);
        assert_eq!(plain_outcome.evaluator_calls, traced_outcome.evaluator_calls);
        assert_eq!(plain_inputs, traced_inputs);
        assert_eq!(plain.coordinates_angstrom, traced.coordinates_angstrom);
        assert_eq!(plain.energy_kcal_per_mol.to_bits(), traced.energy_kcal_per_mol.to_bits());
        assert!(trajectory.is_truncated());
        assert!(!trajectory.is_complete());
        assert!(trajectory.states.len() <= crate::trajectory::MAX_STATES);
        assert!(trajectory.events.len() <= crate::trajectory::MAX_EVENTS);
    }

    #[test]
    fn trajectory_records_partial_failure() {
        let config = config();
        let mut candidate = candidate();
        let mut calls = 0usize;
        let mut failing = |positions: &[Vec3], forces: &mut [Vec3]| {
            calls += 1;
            if calls == 2 {
                return Err(EvaluationError::new("synthetic evaluator failure"));
            }
            quadratic(positions, forces)
        };
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut candidate, &config, &mut failing, &mut trajectory);
        assert!(outcome.error.is_some());
        assert!(trajectory.is_complete());
        assert_eq!(trajectory.status, crate::trajectory::TraceStatus::Complete);
        assert!(trajectory.truncated_reason.is_none());
        assert!(!trajectory.events.iter().any(|event| event.kind == crate::trajectory::TrajectoryEventKind::TraceError));
        assert!(trajectory.events.iter().any(|event| event.kind == crate::trajectory::TrajectoryEventKind::RunEnd));
        assert_eq!(trajectory.candidate_runs.len(), 1);
        assert_eq!(trajectory.candidate_runs[0].status, crate::trajectory::CandidateRunStatus::EvaluationFailed);
    }

    #[test]
    fn trajectory_admission_rejects_oversized_grid() {
        let input = crate::model::SearchInput {
            source_seed: [0; 32],
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            legacy_all_atom_centroid: true,
            ligand_atoms: vec![],
            ligand_anchors: vec![],
            receptor_atoms: vec![],
            surface_samples: vec![],
        };
        let config = SearchConfig { refinement_keep: 8_193, refinement_steps: 1, ..SearchConfig::default() };
        assert!(crate::trajectory::Trajectory::admission_error(&input, &config).is_some());
    }

    #[test]
    fn applied_translation_and_rotation_clamp_at_configured_bounds() {
        let config = SearchConfig {
            translation_step_angstrom2_per_kcal: 1.0,
            rotation_step_per_torque: 1.0,
            maximum_translation_step_angstrom: 0.1,
            maximum_rotation_step_radians: 0.05,
            ..SearchConfig::default()
        };
        let mut coordinates = [Vec3::new(-1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let zero = [Vec3::default(); 2];
        let step = rigid_step(&mut coordinates, &zero, &config).unwrap();
        assert_eq!(step.translation, Vec3::default());
        assert_eq!(step.rotation_vector, Vec3::default());

        let mut coordinates = [Vec3::new(-1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let force = [Vec3::new(100.0, 0.0, 0.0); 2];
        let step = rigid_step(&mut coordinates, &force, &config).unwrap();
        assert!((step.translation.norm() - 0.1).abs() < 1.0e-12);

        let mut coordinates = [Vec3::new(-1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let torque = [Vec3::new(0.0, -1.0, 0.0), Vec3::new(0.0, 1.0, 0.0)];
        let step = rigid_step(&mut coordinates, &torque, &config).unwrap();
        assert!((step.rotation_vector.norm() - 0.05).abs() < 1.0e-12);
        assert!(step.rotation_vector.z > 0.0);

        let mut coordinates = [Vec3::new(-1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let bad = [Vec3::new(f64::INFINITY, 0.0, 0.0); 2];
        assert!(rigid_step(&mut coordinates, &bad, &config).is_err());
    }

    #[test]
    fn sealed_recorder_preserves_candidate_results_bit_for_bit() {
        let config = SearchConfig { refinement_steps: 4, ..SearchConfig::default() };
        let mut plain = candidate();
        let plain_outcome = refine_candidate(&mut plain, &config, &mut quadratic);

        let mut trajectory = crate::trajectory::Trajectory::default();
        trajectory.seal_for_test();
        assert!(trajectory.is_truncated());
        let mut traced = candidate();
        let traced_outcome = refine_candidate_recorded(&mut traced, &config, &mut quadratic, &mut trajectory);
        assert_eq!(plain_outcome.evaluator_calls, traced_outcome.evaluator_calls);
        assert_eq!(plain_outcome.error.is_some(), traced_outcome.error.is_some());
        assert_eq!(plain.energy_kcal_per_mol.to_bits(), traced.energy_kcal_per_mol.to_bits());
        for (a, b) in plain.coordinates_angstrom.iter().zip(traced.coordinates_angstrom.iter()) {
            assert_eq!(a.x.to_bits(), b.x.to_bits());
            assert_eq!(a.y.to_bits(), b.y.to_bits());
            assert_eq!(a.z.to_bits(), b.z.to_bits());
        }
    }

    #[test]
    fn applied_vectors_match_the_two_point_force_torque_oracle() {
        let a = 2.0_f64;
        let b = 3.0_f64;
        let forces = [Vec3::new(a, -b, 0.0), Vec3::new(a, b, 0.0)];
        let config = SearchConfig {
            translation_step_angstrom2_per_kcal: 1.0,
            rotation_step_per_torque: 1.0,
            maximum_translation_step_angstrom: 10.0,
            maximum_rotation_step_radians: 10.0,
            ..SearchConfig::default()
        };
        let mut coordinates = [Vec3::new(-1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let step = rigid_step(&mut coordinates, &forces, &config).unwrap();
        assert!((step.force_mean.x - a).abs() < 1.0e-12);
        assert!(step.force_mean.y.abs() < 1.0e-12);
        assert!((step.torque_mean.z - b).abs() < 1.0e-12);
        assert!((step.translation.x - a).abs() < 1.0e-12);
        assert!((step.rotation_vector.z - b).abs() < 1.0e-12);
        let (sin, cos) = b.sin_cos();
        assert!((coordinates[0].x - (a - cos)).abs() < 1.0e-12);
        assert!((coordinates[0].y + sin).abs() < 1.0e-12);
        assert!((coordinates[1].x - (a + cos)).abs() < 1.0e-12);
        assert!((coordinates[1].y - sin).abs() < 1.0e-12);

        for (translation_cap, rotation_cap, expect_t, expect_r) in [
            (0.5_f64, 0.5_f64, 0.5_f64, 0.5_f64),
            (a, b, a, b),
            (5.0_f64, 5.0_f64, a, b),
        ] {
            let config = SearchConfig {
                translation_step_angstrom2_per_kcal: 1.0,
                rotation_step_per_torque: 1.0,
                maximum_translation_step_angstrom: translation_cap,
                maximum_rotation_step_radians: rotation_cap,
                ..SearchConfig::default()
            };
            let mut coordinates = [Vec3::new(-1.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
            let step = rigid_step(&mut coordinates, &forces, &config).unwrap();
            assert!((step.translation.norm() - expect_t).abs() < 1.0e-12);
            assert!((step.rotation_vector.norm() - expect_r).abs() < 1.0e-12);
        }
    }

    #[test]
    fn trajectory_and_noop_paths_are_bit_identical_at_t02_boundaries() {
        for steps in [0usize, 1, 4, 12, 128] {
            let config = SearchConfig { refinement_steps: steps, ..SearchConfig::default() };
            let mut plain = candidate();
            let plain_outcome = refine_candidate(&mut plain, &config, &mut quadratic);
            let mut traced = candidate();
            let mut trajectory = crate::trajectory::Trajectory::default();
            let traced_outcome = refine_candidate_recorded(&mut traced, &config, &mut quadratic, &mut trajectory);
            assert_eq!(plain_outcome.evaluator_calls, traced_outcome.evaluator_calls);
            assert_eq!(plain.energy_kcal_per_mol.to_bits(), traced.energy_kcal_per_mol.to_bits());
            assert_eq!(plain.coordinates_angstrom.len(), traced.coordinates_angstrom.len());
            for (a, b) in plain.coordinates_angstrom.iter().zip(traced.coordinates_angstrom.iter()) {
                assert_eq!(a.x.to_bits(), b.x.to_bits());
                assert_eq!(a.y.to_bits(), b.y.to_bits());
                assert_eq!(a.z.to_bits(), b.z.to_bits());
            }
            assert!(trajectory.is_complete());
            assert_eq!(trajectory.states.len(), steps + 1);
            assert_eq!(trajectory.evaluations.len(), steps + 1);
            assert_eq!(trajectory.steps.len(), steps);
            assert_eq!(trajectory.events.len(), 4 * steps + 4);
        }
    }

    #[test]
    fn trajectory_typed_failure_distinguishes_nonfinite_energy_and_force() {
        let config = SearchConfig { refinement_steps: 0, ..SearchConfig::default() };
        let mut energy_bad = |_positions: &[Vec3], _forces: &mut [Vec3]| Ok(f64::NAN);
        let mut energy_candidate = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut energy_candidate, &config, &mut energy_bad, &mut trajectory);
        assert!(outcome.error.is_some());
        assert_eq!(trajectory.evaluations[0].outcome, crate::trajectory::EvaluationOutcome::NonFiniteEnergy);
        assert_eq!(trajectory.candidate_runs[0].status, crate::trajectory::CandidateRunStatus::EvaluationFailed);

        let mut force_bad = |_positions: &[Vec3], forces: &mut [Vec3]| {
            forces[0] = Vec3::new(f64::INFINITY, 0.0, 0.0);
            Ok(0.0)
        };
        let mut force_candidate = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        let outcome = refine_candidate_recorded(&mut force_candidate, &config, &mut force_bad, &mut trajectory);
        assert!(outcome.error.is_some());
        assert_eq!(trajectory.evaluations[0].outcome, crate::trajectory::EvaluationOutcome::NonFiniteForce);
    }

    #[test]
    fn observer_fault_does_not_change_refinement_outcome() {
        let config = SearchConfig { refinement_steps: 4, ..SearchConfig::default() };
        let mut plain = candidate();
        let plain_outcome = refine_candidate(&mut plain, &config, &mut quadratic);
        *OBSERVATION_FAULT
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()) = Some(std::thread::current().id());
        let mut traced = candidate();
        let mut trajectory = crate::trajectory::Trajectory::default();
        let traced_outcome = refine_candidate_recorded(&mut traced, &config, &mut quadratic, &mut trajectory);
        *OBSERVATION_FAULT
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()) = None;
        assert_eq!(plain_outcome.evaluator_calls, traced_outcome.evaluator_calls);
        assert_eq!(plain.energy_kcal_per_mol.to_bits(), traced.energy_kcal_per_mol.to_bits());
        for (a, b) in plain.coordinates_angstrom.iter().zip(traced.coordinates_angstrom.iter()) {
            assert_eq!(a.x.to_bits(), b.x.to_bits());
            assert_eq!(a.y.to_bits(), b.y.to_bits());
            assert_eq!(a.z.to_bits(), b.z.to_bits());
        }
        assert!(traced_outcome.final_observation.is_none());
    }

    #[test]
    fn trace_preserves_pre_image_and_identity_order() {
        let config = config();
        let mut traced = candidate();
        let pre = traced.coordinates_angstrom.clone();
        let trace = refine_with_trace(&mut traced, &config, &mut quadratic);
        assert_eq!(trace.pre_coordinates_angstrom, pre);
        assert_eq!(trace.post_coordinates_angstrom.len(), pre.len());
        assert!(trace
            .post_coordinates_angstrom
            .iter()
            .all(|position| position.is_finite()));
    }
}

#[cfg(all(test, feature = "research-instrumentation"))]
mod o1_energy_terms {
    use super::*;
    use crate::error::EvaluationError;
    use crate::geometry::Vec3;
    use crate::model::{AnchorId, CandidateKey, PlacementMode, SurfaceId};
    use crate::short_range::EnergyTerms;
    use crate::surface::Candidate;

    struct TermsEvaluator {
        energy: f64,
        terms: Option<EnergyTerms>,
    }

    impl EnergyForceEvaluator for TermsEvaluator {
        fn energy_and_forces(
            &mut self,
            _positions_angstrom: &[Vec3],
            forces_kcal_per_mol_angstrom: &mut [Vec3],
        ) -> Result<f64, EvaluationError> {
            forces_kcal_per_mol_angstrom.fill(Vec3::new(0.0, 0.0, 0.0));
            Ok(self.energy)
        }

        fn take_energy_terms(&mut self) -> Option<EnergyTerms> {
            self.terms.take()
        }
    }

    fn candidate() -> Candidate {
        Candidate {
            slot_index: 0,
            key: CandidateKey {
                orientation_index: 0,
                primary_surface_id: SurfaceId(1),
                primary_ligand_anchor_id: AnchorId(1),
                secondary_surface_id: None,
                secondary_ligand_anchor_id: None,
            },
            placement_mode: PlacementMode::SingleAnchorFallback,
            coordinates_angstrom: vec![
                Vec3::new(0.0, 0.0, 0.0),
                Vec3::new(1.0, 0.0, 0.0),
                Vec3::new(0.0, 1.0, 0.0),
            ],
            anchor_alignment_cosine: 1.0,
            anchor_fit_rmsd_angstrom: 0.0,
            coarse_score: 0.0,
            detailed_score: 0.0,
            energy_kcal_per_mol: f64::INFINITY,
            minimum_receptor_gap_angstrom: None,
            energy_terms: None,
        }
    }

    fn terms(energy: f64) -> EnergyTerms {
        EnergyTerms {
            shape: energy,
            lj: 0.0,
            coulomb: 0.0,
            lj_repulsion: 0.0,
            lj_attraction: 0.0,
        }
    }

    #[test]
    fn o1_export_is_off_by_default_and_requires_the_flag() {
        let config = SearchConfig {
            refinement_steps: 0,
            ..SearchConfig::default()
        };
        let mut legacy = candidate();
        let mut evaluator = TermsEvaluator {
            energy: -5.0,
            terms: Some(terms(-5.0)),
        };
        let outcome = refine_candidate(&mut legacy, &config, &mut evaluator);
        assert!(outcome.error.is_none());
        assert!(legacy.energy_terms.is_none());
        assert_eq!(legacy.energy_kcal_per_mol, -5.0);
    }

    #[test]
    fn o1_export_binds_the_final_accepted_pose_and_energy() {
        let config = SearchConfig {
            refinement_steps: 0,
            export_energy_terms: true,
            ..SearchConfig::default()
        };
        let mut exported = candidate();
        let mut evaluator = TermsEvaluator {
            energy: -5.0,
            terms: Some(terms(-5.0)),
        };
        let outcome = refine_candidate(&mut exported, &config, &mut evaluator);
        assert!(outcome.error.is_none());
        let captured = exported.energy_terms.expect("terms");
        assert_eq!(captured.shape, -5.0);
        assert_eq!(captured.total(), exported.energy_kcal_per_mol);
    }

    #[test]
    fn o1_term_sum_mismatch_is_dropped_not_exported() {
        let config = SearchConfig {
            refinement_steps: 0,
            export_energy_terms: true,
            ..SearchConfig::default()
        };
        let mut exported = candidate();
        let mut evaluator = TermsEvaluator {
            energy: -5.0,
            terms: Some(terms(-4.0)),
        };
        let outcome = refine_candidate(&mut exported, &config, &mut evaluator);
        assert!(outcome.error.is_none());
        assert!(exported.energy_terms.is_none());
    }

    #[test]
    fn o11_r10_observer_overhead_split() {
        use std::hint::black_box;
        use std::time::Instant;
        fn local_quadratic(positions: &[Vec3], forces: &mut [Vec3]) -> Result<f64, EvaluationError> {
            let mut energy = 0.0_f64;
            for (index, position) in positions.iter().enumerate() {
                energy += position.norm_squared();
                forces[index] = position.scale(-2.0);
            }
            Ok(energy)
        }

        let config = SearchConfig { refinement_steps: 16, ..SearchConfig::default() };
        let identity = crate::trajectory::TrajectoryIdentity {
            search_input_sha256: Some("11".repeat(32)),
            search_config_sha256: Some("22".repeat(32)),
            evaluator_config_sha256: Some("33".repeat(32)),
            candidate_universe_sha256: Some("44".repeat(32)),
            source_manifest_sha256: Some("55".repeat(32)),
            production_receipt_sha256: Some("66".repeat(32)),
        };
        let mapping = crate::trajectory::TrajectoryAtomMapping { atom_count: 3, heavy_atom_indices: vec![0, 1, 2] };
        let mut off_ms = Vec::new();
        let mut collect_ms = Vec::new();
        let mut json_ms = Vec::new();
        let mut pairs = 0usize;
        let mut calls_ok = true;
        let mut energy_ok = true;
        for pair in 0..8usize {
            let order = if pair % 2 == 0 { [true, false] } else { [false, true] };
            let mut off_result = None;
            let mut on_result = None;
            for recorded in order {
                if recorded {
                    let mut candidate = candidate();
                    let mut trajectory = crate::trajectory::Trajectory::default();
                    let start = Instant::now();
                    let outcome = refine_candidate_recorded(&mut candidate, &config, &mut local_quadratic, &mut trajectory);
                    collect_ms.push(start.elapsed().as_secs_f64() * 1_000.0);
                    let start_json = Instant::now();
                    let native_json = trajectory.to_json(&identity, &mapping).expect("native trajectory must serialize");
                    json_ms.push(start_json.elapsed().as_secs_f64() * 1_000.0);
                    black_box(&native_json);
                    on_result = Some((outcome.evaluator_calls, candidate.energy_kcal_per_mol.to_bits()));
                } else {
                    let mut candidate = candidate();
                    let start = Instant::now();
                    let outcome = refine_candidate(&mut candidate, &config, &mut local_quadratic);
                    off_ms.push(start.elapsed().as_secs_f64() * 1_000.0);
                    black_box(&outcome);
                    off_result = Some((outcome.evaluator_calls, candidate.energy_kcal_per_mol.to_bits()));
                }
            }
            if let (Some(off), Some(on)) = (off_result, on_result) {
                pairs += 1;
                calls_ok &= off.0 == on.0;
                energy_ok &= off.1 == on.1;
            }
        }
        let median = |values: &mut Vec<f64>| {
            values.sort_by(|a, b| a.partial_cmp(b).expect("finite timings"));
            values[values.len() / 2]
        };
        let off_median = median(&mut off_ms);
        let collect_median = median(&mut collect_ms);
        let json_median = median(&mut json_ms);
        let collect_overhead = (collect_median - off_median) / off_median * 100.0;
        let total_overhead = (collect_median + json_median - off_median) / off_median * 100.0;
        eprintln!(
            "O11R10 {{\"pairs\":{pairs},\"runs\":{},\"steps\":16,\"off_ms\":{off_median:.6},\"collect_ms\":{collect_median:.6},\"json_ms\":{json_median:.6},\"collect_overhead_pct\":{collect_overhead:.3},\"total_overhead_pct\":{total_overhead:.3},\"floor_met\":{},\"calls_ok\":{calls_ok},\"energy_bits_ok\":{energy_ok}}}",
            off_ms.len() + collect_ms.len(),
            off_median >= 50.0,
        );
        assert!(calls_ok && energy_ok, "observer must not change refinement outcome");
    }

}

#[cfg(all(test, feature = "research-instrumentation"))]
mod acceptance_policy_parity {
    use super::*;
    use crate::backtracking::BacktrackingPolicy;
    use crate::error::EvaluationError;
    use crate::geometry::Vec3;
    use crate::model::{AnchorId, CandidateKey, PlacementMode, SearchConfig, SurfaceId};
    use crate::surface::Candidate;
    use std::cell::RefCell;
    use std::rc::Rc;

    const WELL_OFFSET: f64 = 0.075;
    const WELL_STIFFNESS: f64 = 1_000.0;

    fn candidate() -> Candidate {
        Candidate {
            slot_index: 0,
            key: CandidateKey {
                orientation_index: 0,
                primary_surface_id: SurfaceId(1),
                primary_ligand_anchor_id: AnchorId(1),
                secondary_surface_id: None,
                secondary_ligand_anchor_id: None,
            },
            placement_mode: PlacementMode::SingleAnchorFallback,
            coordinates_angstrom: vec![
                Vec3::new(0.0, 0.0, 0.0),
                Vec3::new(0.4, 0.0, 0.0),
                Vec3::new(-0.4, 0.0, 0.0),
            ],
            anchor_alignment_cosine: 1.0,
            anchor_fit_rmsd_angstrom: 0.0,
            coarse_score: 0.0,
            detailed_score: 0.0,
            energy_kcal_per_mol: f64::INFINITY,
            minimum_receptor_gap_angstrom: None,
            energy_terms: None,
        }
    }

    fn config(steps: usize) -> SearchConfig {
        SearchConfig {
            refinement_steps: steps,
            ..SearchConfig::default()
        }
    }

    fn policy(steps: usize, trials: usize) -> BacktrackingPolicy {
        BacktrackingPolicy {
            initial_alpha: 1.0,
            backtracking_factor: 0.5,
            max_trials_per_step: trials,
            max_steps: steps,
        }
    }

    /// Energy well displaced from the start along +x with the force equal to the
    /// negative gradient. A full step (clamped to the 0.25 A maximum) overshoots
    /// the well and raises the energy; a half step lands closer and lowers it.
    fn well(
        log: Rc<RefCell<Vec<(f64, f64)>>>,
    ) -> impl FnMut(&[Vec3], &mut [Vec3]) -> Result<f64, EvaluationError> {
        move |positions: &[Vec3], forces: &mut [Vec3]| {
            let delta = positions[0].x;
            let energy = 3.0 * WELL_STIFFNESS * (delta - WELL_OFFSET).powi(2);
            let force = -2.0 * WELL_STIFFNESS * (delta - WELL_OFFSET);
            for slot in forces.iter_mut() {
                *slot = Vec3::new(force, 0.0, 0.0);
            }
            log.borrow_mut().push((delta, energy));
            Ok(energy)
        }
    }

    fn quadratic(
        log: Rc<RefCell<Vec<(f64, f64)>>>,
    ) -> impl FnMut(&[Vec3], &mut [Vec3]) -> Result<f64, EvaluationError> {
        move |positions: &[Vec3], forces: &mut [Vec3]| {
            let mut energy = 0.0;
            for (index, position) in positions.iter().enumerate() {
                energy += position.norm_squared();
                forces[index] = position.scale(-2.0);
            }
            log.borrow_mut().push((positions[0].x, energy));
            Ok(energy)
        }
    }

    #[test]
    fn no_rejection_parity_evaluates_identical_poses() {
        let config = config(4);
        let plain_log = Rc::new(RefCell::new(Vec::new()));
        let backtrack_log = Rc::new(RefCell::new(Vec::new()));
        let mut plain = candidate();
        let mut backtracking = candidate();
        let mut plain_eval = quadratic(plain_log.clone());
        let mut backtrack_eval = quadratic(backtrack_log.clone());
        let plain_outcome =
            refine_candidate_recorded(&mut plain, &config, &mut plain_eval, &mut crate::trajectory::NoopRecorder);
        let back_outcome =
            refine_candidate_backtracking(&mut backtracking, &config, &mut backtrack_eval, policy(4, 4));
        let plain_log = plain_log.borrow();
        let backtrack_log = backtrack_log.borrow();
        assert_eq!(plain_log.len(), backtrack_log.len());
        for (left, right) in plain_log.iter().zip(backtrack_log.iter()) {
            assert_eq!(left.0.to_bits(), right.0.to_bits());
            assert_eq!(left.1.to_bits(), right.1.to_bits());
        }
        assert_eq!(plain_outcome.evaluator_calls, back_outcome.evaluator_calls);
        assert_eq!(plain.coordinates_angstrom, backtracking.coordinates_angstrom);
        assert!(plain_outcome.error.is_none() && back_outcome.error.is_none());
    }

    #[test]
    fn rejection_keeps_committed_state_and_retries_from_the_same_base() {
        let config = config(1);
        let plain_log = Rc::new(RefCell::new(Vec::new()));
        let back_log = Rc::new(RefCell::new(Vec::new()));
        let mut plain = candidate();
        let mut backtracking = candidate();
        let mut plain_eval = well(plain_log.clone());
        let mut back_eval = well(back_log.clone());
        let plain_outcome =
            refine_candidate_recorded(&mut plain, &config, &mut plain_eval, &mut crate::trajectory::NoopRecorder);
        let back_outcome =
            refine_candidate_backtracking(&mut backtracking, &config, &mut back_eval, policy(1, 4));
        let plain_log = plain_log.borrow();
        let back_log = back_log.borrow();
        assert_eq!(plain_log[1].0.to_bits(), back_log[1].0.to_bits());
        let (delta_full, energy_full) = plain_log[1];
        let (delta_half, energy_half) = back_log[2];
        assert!(energy_full > plain_log[0].1);
        assert!(energy_half <= back_log[0].1);
        assert_eq!(delta_half.to_bits(), (delta_full * 0.5).to_bits());
        assert_eq!(back_outcome.evaluator_calls, 3);
        assert_eq!(backtracking.coordinates_angstrom[0].x.to_bits(), delta_half.to_bits());
        assert_eq!(plain.coordinates_angstrom[0].x.to_bits(), delta_full.to_bits());
        assert!(plain_outcome.error.is_none() && back_outcome.error.is_none());
    }

    #[test]
    fn exhausted_retries_keep_the_state_and_report_trials_exhausted() {
        let config = config(1);
        let log = Rc::new(RefCell::new(Vec::new()));
        let mut subject = candidate();
        let mut eval = well(log);
        let outcome = refine_candidate_backtracking(&mut subject, &config, &mut eval, policy(1, 1));
        assert_eq!(outcome.stop_reason.as_deref(), Some("TrialsExhausted"));
        assert_eq!(outcome.evaluator_calls, 2);
        assert_eq!(subject.coordinates_angstrom[0].x.to_bits(), 0.0_f64.to_bits());
    }

    #[test]
    fn non_finite_energy_is_rejected_without_committing() {
        let config = config(1);
        let mut subject = candidate();
        let mut eval = |positions: &[Vec3], forces: &mut [Vec3]| -> Result<f64, EvaluationError> {
            let delta = positions[0].x;
            if delta > 0.2 {
                return Ok(f64::NAN);
            }
            let energy = 3.0 * WELL_STIFFNESS * (delta - WELL_OFFSET).powi(2);
            let force = -2.0 * WELL_STIFFNESS * (delta - WELL_OFFSET);
            for slot in forces.iter_mut() {
                *slot = Vec3::new(force, 0.0, 0.0);
            }
            Ok(energy)
        };
        let outcome = refine_candidate_backtracking(&mut subject, &config, &mut eval, policy(1, 4));
        assert_eq!(subject.coordinates_angstrom[0].x.to_bits(), 0.125_f64.to_bits());
        assert!(outcome.error.is_none());
    }

    #[test]
    fn repeated_runs_are_bitwise_identical() {
        let config = config(2);
        let run = || {
            let log = Rc::new(RefCell::new(Vec::new()));
            let mut subject = candidate();
            let mut eval = well(log);
            let outcome = refine_candidate_backtracking(&mut subject, &config, &mut eval, policy(2, 4));
            (subject.coordinates_angstrom, outcome.evaluator_calls)
        };
        let (first, calls_a) = run();
        let (second, calls_b) = run();
        assert_eq!(calls_a, calls_b);
        assert_eq!(first.len(), second.len());
        for (a, b) in first.iter().zip(second.iter()) {
            assert_eq!(a.x.to_bits(), b.x.to_bits());
            assert_eq!(a.y.to_bits(), b.y.to_bits());
            assert_eq!(a.z.to_bits(), b.z.to_bits());
        }
    }
}
