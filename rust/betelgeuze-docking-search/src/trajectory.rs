//! Research-only refinement trajectory observation.
//!
//! The recorder is a pure observer: it never changes refinement arithmetic,
//! never calls the evaluator, and never participates in production digests.
//! It is deliberately bounded and seals itself one-way when a cap is reached.

use std::mem::size_of;

use crate::model::{SearchConfig, SearchInput};
use crate::Vec3;

pub const MAX_STATES: usize = 16_384;
pub const MAX_EVALUATIONS: usize = 16_384;
pub const MAX_STEPS: usize = 16_384;
pub const MAX_CANDIDATE_RUNS: usize = 16_384;
pub const MAX_EVENTS: usize = 65_536;
pub const MAX_TRACE_BYTES: usize = 64 * 1024 * 1024;
pub const MAX_RECORDER_MEMORY_BYTES: usize = 256 * 1024 * 1024;
/// JSON/terminal reserve that normal records may not consume.
pub const TERMINAL_SERIALIZED_BYTES: usize = 4096;
/// Recorder-owned bytes kept free for terminal events and candidate-run close.
pub const TERMINAL_MEMORY_BYTES: usize = 16 * 1024;
/// Terminal candidate-run slots kept free for one-way truncation.
pub const TERMINAL_CANDIDATE_RUN_RESERVE: usize = 1;
/// Terminal events (`TRACE_ERROR`, `RUN_END`) are always reserved so that a
/// truncated trace still has an explicit, well-formed ending.
pub const TERMINAL_EVENT_RESERVE: usize = 2;
const MAX_ERROR_CHARS: usize = 512;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TrajectoryEventKind {
    RunStart,
    InitialState,
    Evaluation,
    Proposal,
    Decision,
    StateCommit,
    TraceError,
    RunEnd,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StepDecision {
    CommitUnconditional,
    AcceptByObjective,
    RejectByObjective,
    EvaluationFailed,
    InvalidProposal,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EvaluationPhase {
    PreStep,
    Final,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EvaluationOutcome {
    Success,
    EvaluatorFailure,
    NonFiniteEnergy,
    NonFiniteForce,
}

/// Typed classification of an evaluator failure. Production errors keep their
/// existing `SearchErrorCode` and detail; this type only feeds observation.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EvaluationFailureKind {
    EvaluatorFailure,
    NonFiniteEnergy,
    NonFiniteForce,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CandidateFailureKind {
    EvaluationFailed,
    InvalidProposal,
    TraceTruncated,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FailureObservation {
    pub kind: CandidateFailureKind,
    pub detail: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CandidateRunStatus {
    Succeeded,
    EvaluationFailed,
    InvalidProposal,
    TraceTruncated,
}

#[derive(Clone, Debug, PartialEq)]
pub struct CandidateRunObservation {
    pub slot_index: usize,
    pub status: CandidateRunStatus,
    pub observed_step_count: usize,
    pub last_committed_state_id: Option<u32>,
    pub final_evaluation_id: Option<u32>,
    pub failure: Option<FailureObservation>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum TraceStatus {
    #[default]
    Complete,
    Truncated,
    RecorderFailed,
}

#[derive(Clone, Debug, PartialEq)]
pub struct PoseState {
    pub state_id: u32,
    pub slot_index: usize,
    pub coordinates_angstrom: Vec<[f64; 3]>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct EvaluationObservation {
    pub evaluation_id: u32,
    pub evaluated_state_id: Option<u32>,
    pub slot_index: usize,
    pub step_index: usize,
    pub phase: EvaluationPhase,
    pub energy_kcal_per_mol: Option<f64>,
    pub outcome: EvaluationOutcome,
}

#[derive(Clone, Debug, PartialEq)]
pub struct TrajectoryEvent {
    pub sequence: u32,
    pub kind: TrajectoryEventKind,
    pub slot_index: usize,
    pub step_index: usize,
    pub state_id: Option<u32>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct RefinementStepObservation {
    pub slot_index: usize,
    pub step_index: usize,
    pub evaluation_id: Option<u32>,
    pub decision: StepDecision,
    pub pre_state_id: Option<u32>,
    pub proposed_state_id: Option<u32>,
    pub committed_state_id: Option<u32>,
    pub force_mean: Option<[f64; 3]>,
    pub torque_mean: Option<[f64; 3]>,
    pub translation: Option<[f64; 3]>,
    pub rotation_vector: Option<[f64; 3]>,
    pub error: Option<String>,
}

#[derive(Clone, Debug, PartialEq)]
struct ActiveRun {
    slot_index: usize,
    observed_step_count: usize,
    last_committed_state_id: Option<u32>,
    final_evaluation_id: Option<u32>,
    failure: Option<FailureObservation>,
}

/// One backtracking trial event. Trials are scalar and reference the accepted
/// state around them; they never create PoseStates.
#[derive(Clone, Debug, PartialEq)]
pub struct BacktrackingTrialObservation {
    pub candidate_run_id: u32,
    pub slot_index: usize,
    pub step_index: usize,
    pub trial_index: usize,
    pub alpha: f64,
    pub energy_before: f64,
    pub trial_energy: Option<f64>,
    pub accepted: bool,
    pub rejection_reason: Option<String>,
    pub evaluator_call_index: Option<usize>,
    pub base_coordinates: Option<Vec<[f64; 3]>>,
    pub trial_coordinates: Option<Vec<[f64; 3]>>,
    pub force_vectors: Option<Vec<[f64; 3]>>,
    pub force_mean: Option<[f64; 3]>,
    pub translation: Option<[f64; 3]>,
    pub rotation_vector: Option<[f64; 3]>,
    pub translation_proposed: Option<[f64; 3]>,
    pub rotation_proposed: Option<[f64; 3]>,
    pub translation_clipped: Option<bool>,
    pub rotation_clipped: Option<bool>,
}

#[derive(Clone, Debug, PartialEq, Default)]
pub struct Trajectory {
    pub states: Vec<PoseState>,
    pub evaluations: Vec<EvaluationObservation>,
    pub events: Vec<TrajectoryEvent>,
    pub steps: Vec<RefinementStepObservation>,
    pub candidate_runs: Vec<CandidateRunObservation>,
    pub trials: Vec<BacktrackingTrialObservation>,
    pub actual_evaluator_calls: usize,
    pub status: TraceStatus,
    pub truncated_reason: Option<String>,
    #[cfg(test)]
    pub(crate) test_memory_limit: Option<usize>,
    sealed: bool,
    active: Option<ActiveRun>,
}

fn write_identity_field(out: &mut String, name: &str, value: &Option<String>) {
    use std::fmt::Write as _;
    write!(out, "\"{name}\":").expect("String write cannot fail");
    match value {
        Some(value) => write!(out, "\"{}\"", json_escape(value)).expect("String write cannot fail"),
        None => out.push_str("null"),
    }
}

impl Trajectory {
    #[must_use]
    pub fn is_complete(&self) -> bool {
        self.status == TraceStatus::Complete
    }

    #[must_use]
    pub fn is_truncated(&self) -> bool {
        self.status == TraceStatus::Truncated
    }

    fn dynamic_payload_bytes(&self) -> Option<usize> {
        let mut bytes = self.truncated_reason.as_ref().map_or(0, String::capacity);
        for step in &self.steps {
            if let Some(error) = &step.error {
                bytes = bytes.checked_add(error.capacity())?;
            }
        }
        for run in &self.candidate_runs {
            if let Some(failure) = &run.failure {
                bytes = bytes.checked_add(failure.detail.capacity())?;
            }
        }
        if let Some(active) = &self.active {
            if let Some(failure) = &active.failure {
                bytes = bytes.checked_add(failure.detail.capacity())?;
            }
        }
        Some(bytes)
    }

    fn ensure_terminal_event_capacity(&mut self) {
        let needed = self.events.len() + TERMINAL_EVENT_RESERVE;
        if self.events.capacity() < needed {
            self.events.reserve_exact(needed - self.events.len());
        }
    }

    fn truncate(&mut self, reason: &str) {
        if self.sealed {
            return;
        }
        self.sealed = true;
        self.status = TraceStatus::Truncated;
        self.truncated_reason = Some(bounded_error(reason));
        if let Some(active) = self.active.take() {
            let _ = self.force_event(
                TrajectoryEventKind::TraceError,
                active.slot_index,
                active.observed_step_count,
                active.last_committed_state_id,
                true,
            );
            let _ = self.force_event(
                TrajectoryEventKind::RunEnd,
                active.slot_index,
                active.observed_step_count,
                active.last_committed_state_id,
                true,
            );
            self.push_candidate_run(CandidateRunObservation {
                slot_index: active.slot_index,
                status: CandidateRunStatus::TraceTruncated,
                observed_step_count: active.observed_step_count,
                last_committed_state_id: active.last_committed_state_id,
                final_evaluation_id: active.final_evaluation_id,
                failure: Some(FailureObservation {
                    kind: CandidateFailureKind::TraceTruncated,
                    detail: bounded_error(reason),
                }),
            });
        }
    }

    /// Called once after all candidate refinements have finished.
    pub fn finalize(&mut self) {
        if self.sealed {
            return;
        }
        if self.active.is_some() {
            self.truncate("candidate run did not finish");
            return;
        }
        self.status = TraceStatus::Complete;
    }

    fn serialized_bytes(&self) -> Option<usize> {
        let mut bytes = 0usize;
        for state in &self.states {
            bytes = bytes.checked_add(32)?;
            bytes = bytes.checked_add(state.coordinates_angstrom.len().checked_mul(24)?)?;
        }
        bytes = bytes.checked_add(self.evaluations.len().checked_mul(64)?)?;
        bytes = bytes.checked_add(self.events.len().checked_mul(32)?)?;
        bytes = bytes.checked_add(self.steps.len().checked_mul(192)?)?;
        bytes = bytes.checked_add(self.candidate_runs.len().checked_mul(96)?)?;
        bytes = bytes.checked_add(self.trials.len().checked_mul(96)?)?;
        if let Some(reason) = &self.truncated_reason {
            bytes = bytes.checked_add(reason.len())?;
        }
        for run in &self.candidate_runs {
            if let Some(failure) = &run.failure {
                bytes = bytes.checked_add(failure.detail.len())?;
            }
        }
        Some(bytes)
    }

    fn memory_bytes(&self) -> Option<usize> {
        let mut bytes = self
            .states
            .capacity()
            .checked_mul(size_of::<PoseState>())?;
        for state in &self.states {
            bytes = bytes.checked_add(
                state
                    .coordinates_angstrom
                    .capacity()
                    .checked_mul(size_of::<[f64; 3]>())?,
            )?;
        }
        bytes = bytes.checked_add(
            self.evaluations
                .capacity()
                .checked_mul(size_of::<EvaluationObservation>())?,
        )?;
        bytes = bytes.checked_add(
            self.events
                .capacity()
                .checked_mul(size_of::<TrajectoryEvent>())?,
        )?;
        bytes = bytes.checked_add(
            self.steps
                .capacity()
                .checked_mul(size_of::<RefinementStepObservation>())?,
        )?;
        bytes = bytes.checked_add(
            self.candidate_runs
                .capacity()
                .checked_mul(size_of::<CandidateRunObservation>())?,
        )?;
        bytes = bytes.checked_add(self.dynamic_payload_bytes()?)?;
        Some(bytes)
    }

    fn projected_capacity(len: usize, capacity: usize, add: usize) -> Option<usize> {
        let needed = len.checked_add(add)?;
        if needed <= capacity {
            Some(capacity)
        } else {
            Some(capacity.saturating_mul(2).max(needed))
        }
    }

    fn projected_memory_bytes(
        &self,
        states: usize,
        evaluations: usize,
        steps: usize,
        events: usize,
        runs: usize,
        extra_bytes: usize,
    ) -> Option<usize> {
        let mut bytes = Self::projected_capacity(self.states.len(), self.states.capacity(), states)?
            .checked_mul(size_of::<PoseState>())?;
        for state in &self.states {
            bytes = bytes.checked_add(
                state.coordinates_angstrom.capacity().checked_mul(size_of::<[f64; 3]>())?,
            )?;
        }
        bytes = bytes.checked_add(extra_bytes)?;
        bytes = bytes.checked_add(
            Self::projected_capacity(self.evaluations.len(), self.evaluations.capacity(), evaluations)?
                .checked_mul(size_of::<EvaluationObservation>())?,
        )?;
        bytes = bytes.checked_add(
            Self::projected_capacity(
                self.events.len(),
                self.events.capacity(),
                events.saturating_add(TERMINAL_EVENT_RESERVE),
            )?
            .checked_mul(size_of::<TrajectoryEvent>())?,
        )?;
        bytes = bytes.checked_add(
            Self::projected_capacity(self.steps.len(), self.steps.capacity(), steps)?
                .checked_mul(size_of::<RefinementStepObservation>())?,
        )?;
        bytes = bytes.checked_add(
            Self::projected_capacity(self.candidate_runs.len(), self.candidate_runs.capacity(), runs)?
                .checked_mul(size_of::<CandidateRunObservation>())?,
        )?;
        bytes = bytes.checked_add(self.dynamic_payload_bytes()?)?;
        bytes = bytes.checked_add(TERMINAL_MEMORY_BYTES)?;
        Some(bytes)
    }

    fn reserve(
        &mut self,
        states: usize,
        evaluations: usize,
        steps: usize,
        events: usize,
        runs: usize,
        extra_bytes: usize,
    ) -> bool {
        if self.sealed {
            return false;
        }
        let mut serialized = match self.serialized_bytes().and_then(|b| b.checked_add(extra_bytes)) {
            Some(value) => value,
            None => {
                self.truncate("trajectory byte estimate overflow");
                return false;
            }
        };
        serialized = serialized
            .checked_add(states.saturating_mul(32))
            .unwrap_or(usize::MAX);
        serialized = serialized.saturating_add(TERMINAL_SERIALIZED_BYTES);
        if serialized > MAX_TRACE_BYTES {
            self.truncate("trajectory byte cap reached");
            return false;
        }
        if self.states.len().saturating_add(states) > MAX_STATES {
            self.truncate("trajectory state cap reached");
            return false;
        }
        if self.evaluations.len().saturating_add(evaluations) > MAX_EVALUATIONS {
            self.truncate("trajectory evaluation cap reached");
            return false;
        }
        if self.steps.len().saturating_add(steps) > MAX_STEPS {
            self.truncate("trajectory step cap reached");
            return false;
        }
        if self.events.len().saturating_add(events).saturating_add(TERMINAL_EVENT_RESERVE)
            > MAX_EVENTS
        {
            self.truncate("trajectory event cap reached");
            return false;
        }
        if self
            .candidate_runs
            .len()
            .saturating_add(runs)
            .saturating_add(1)
            > MAX_CANDIDATE_RUNS
        {
            self.truncate("trajectory candidate-run cap reached");
            return false;
        }
        if let Some(memory) =
            self.projected_memory_bytes(states, evaluations, steps, events, runs, extra_bytes)
        {
            #[cfg(test)]
            let limit = self.test_memory_limit.unwrap_or(MAX_RECORDER_MEMORY_BYTES);
            #[cfg(not(test))]
            let limit = MAX_RECORDER_MEMORY_BYTES;
            if memory > limit {
                self.truncate("trajectory recorder memory cap reached");
                return false;
            }
        } else {
            self.truncate("trajectory memory estimate overflow");
            return false;
        }
        true
    }

    fn append_event(
        &mut self,
        kind: TrajectoryEventKind,
        slot_index: usize,
        step_index: usize,
        state_id: Option<u32>,
    ) -> Option<u32> {
        let sequence = u32::try_from(self.events.len()).ok()?;
        self.events.push(TrajectoryEvent {
            sequence,
            kind,
            slot_index,
            step_index,
            state_id,
        });
        Some(sequence)
    }

    fn force_event(
        &mut self,
        kind: TrajectoryEventKind,
        slot_index: usize,
        step_index: usize,
        state_id: Option<u32>,
        terminal: bool,
    ) -> Option<u32> {
        if terminal && kind == TrajectoryEventKind::TraceError && self.events.len() >= MAX_EVENTS {
            return None;
        }
        if self.events.len() >= MAX_EVENTS {
            return None;
        }
        self.append_event(kind, slot_index, step_index, state_id)
    }

    fn push_candidate_run(&mut self, run: CandidateRunObservation) {
        if self.candidate_runs.len() < MAX_CANDIDATE_RUNS {
            self.candidate_runs.push(run);
        }
    }

    fn push_state(&mut self, slot_index: usize, coordinates: &[Vec3]) -> Option<u32> {
        let extra = coordinates
            .len()
            .checked_mul(size_of::<[f64; 3]>())
            .and_then(|value| value.checked_add(size_of::<PoseState>()))?;
        if !self.reserve(1, 0, 0, 0, 0, extra) {
            return None;
        }
        let id = u32::try_from(self.states.len()).ok()?;
        self.states.push(PoseState {
            state_id: id,
            slot_index,
            coordinates_angstrom: coordinates.iter().map(|p| [p.x, p.y, p.z]).collect(),
        });
        Some(id)
    }

    #[cfg(test)]
    pub(crate) fn seal_for_test(&mut self) {
        while self.reserve(0, 0, 0, 1, 0, 0) {
            self.append_event(TrajectoryEventKind::Evaluation, 0, 0, None);
        }
    }

    pub fn estimated_bytes(&self) -> usize {
        self.serialized_bytes().unwrap_or(usize::MAX)
    }

    pub fn admission_error(input: &SearchInput, config: &SearchConfig) -> Option<String> {
        let Some(steps_plus) = config.refinement_steps.checked_add(1) else {
            return Some("trajectory admission rejected: refinement_steps overflow".to_string());
        };
        let Some(states) = config.refinement_keep.checked_mul(steps_plus) else {
            return Some("trajectory admission rejected: refinement_keep x steps overflow".to_string());
        };
        if config.refinement_keep > MAX_CANDIDATE_RUNS {
            return Some(format!("trajectory admission rejected: refinement_keep({}) exceeds {MAX_CANDIDATE_RUNS} candidate runs", config.refinement_keep));
        }
        if states > MAX_STATES {
            return Some(format!(
                "trajectory admission rejected: refinement_keep({}) x (steps+1) exceeds {MAX_STATES} states",
                config.refinement_keep
            ));
        }
        let evaluations = states;
        let Some(steps) = config.refinement_keep.checked_mul(config.refinement_steps) else {
            return Some("trajectory admission rejected: step count overflow".to_string());
        };
        if steps > MAX_STEPS {
            return Some("trajectory admission rejected: step cap exceeded".to_string());
        }
        let Some(events_per_candidate) = config.refinement_steps.checked_mul(4).and_then(|v| v.checked_add(4)) else {
            return Some("trajectory admission rejected: event count overflow".to_string());
        };
        let Some(events) = config.refinement_keep.checked_mul(events_per_candidate) else {
            return Some("trajectory admission rejected: event count overflow".to_string());
        };
        if events > MAX_EVENTS {
            return Some(format!(
                "trajectory admission rejected: estimated {events} events exceeds {MAX_EVENTS}"
            ));
        }
        let Some(per_state) = input
            .ligand_atoms
            .len()
            .checked_mul(size_of::<[f64; 3]>())
            .and_then(|value| value.checked_add(32))
        else {
            return Some("trajectory admission rejected: ligand atom byte cost overflow".to_string());
        };
        let Some(state_bytes) = states.checked_mul(per_state) else {
            return Some("trajectory admission rejected: aggregate byte estimate overflow".to_string());
        };
        let Some(other_bytes) = evaluations
            .checked_mul(64)
            .and_then(|v| v.checked_add(steps.checked_mul(192)?))
            .and_then(|v| v.checked_add(events.checked_mul(32)?))
            .and_then(|v| v.checked_add(config.refinement_keep.checked_mul(96)?))
        else {
            return Some("trajectory admission rejected: aggregate byte estimate overflow".to_string());
        };
        let Some(worst_bytes) = state_bytes.checked_add(other_bytes) else {
            return Some("trajectory admission rejected: aggregate byte estimate overflow".to_string());
        };
        if worst_bytes > MAX_TRACE_BYTES || worst_bytes > MAX_RECORDER_MEMORY_BYTES {
            return Some(format!(
                "trajectory admission rejected: estimated {worst_bytes} bytes exceeds cap"
            ));
        }
        None
    }
}

pub(crate) fn bounded_error(detail: &str) -> String {
    if detail.len() <= MAX_ERROR_CHARS {
        return detail.to_string();
    }
    let mut end = MAX_ERROR_CHARS;
    while end > 0 && !detail.is_char_boundary(end) {
        end -= 1;
    }
    detail[..end].to_string()
}

pub(crate) trait RefinementRecorder {
    fn begin(&mut self, slot_index: usize, coordinates: &[Vec3]) -> Option<u32>;
    fn evaluation(
        &mut self,
        evaluated_state_id: Option<u32>,
        slot_index: usize,
        step_index: usize,
        phase: EvaluationPhase,
        energy_kcal_per_mol: Option<f64>,
        outcome: EvaluationOutcome,
    ) -> Option<u32>;
    fn proposal(&mut self, slot_index: usize, step_index: usize, coordinates: &[Vec3]) -> Option<u32>;
    fn step(&mut self, observation: RefinementStepObservation) -> bool;
    fn trial(&mut self, _observation: BacktrackingTrialObservation) -> bool { false }
    fn account_evaluator_calls(&mut self, _count: usize) {}
    fn finish(
        &mut self,
        state_id: Option<u32>,
        slot_index: usize,
        step_index: usize,
        final_evaluation_id: Option<u32>,
        failure: Option<FailureObservation>,
    );

    /// Whether this recorder consumes observation payloads. The production
    /// Noop path must not pay the cost of constructing them.
    fn captures_observation(&self) -> bool { true }
}

pub(crate) struct NoopRecorder;
impl RefinementRecorder for NoopRecorder {
    fn captures_observation(&self) -> bool { false }
    fn begin(&mut self, _slot_index: usize, _coordinates: &[Vec3]) -> Option<u32> { None }
    fn evaluation(
        &mut self,
        _evaluated_state_id: Option<u32>,
        _slot_index: usize,
        _step_index: usize,
        _phase: EvaluationPhase,
        _energy_kcal_per_mol: Option<f64>,
        _outcome: EvaluationOutcome,
    ) -> Option<u32> { None }
    fn proposal(&mut self, _slot_index: usize, _step_index: usize, _coordinates: &[Vec3]) -> Option<u32> { None }
    fn step(&mut self, _observation: RefinementStepObservation) -> bool { false }
    fn trial(&mut self, _observation: BacktrackingTrialObservation) -> bool { false }
    fn account_evaluator_calls(&mut self, _count: usize) {}
    fn finish(
        &mut self,
        _state_id: Option<u32>,
        _slot_index: usize,
        _step_index: usize,
        _final_evaluation_id: Option<u32>,
        _failure: Option<FailureObservation>,
    ) {}
}

impl RefinementRecorder for Trajectory {
    fn begin(&mut self, slot_index: usize, coordinates: &[Vec3]) -> Option<u32> {
        if self.sealed || self.active.is_some() {
            return None;
        }
        let extra = coordinates
            .len()
            .checked_mul(size_of::<[f64; 3]>())
            .and_then(|value| value.checked_add(size_of::<PoseState>()))?
            .checked_add(2 * size_of::<TrajectoryEvent>())?
            .checked_add(size_of::<CandidateRunObservation>())?
            .checked_add(2 * size_of::<TrajectoryEvent>())?
            .checked_add(2 * MAX_ERROR_CHARS)?;
        if !self.reserve(1, 0, 0, 2, 0, extra) {
            return None;
        }
        // Two initial events are emitted immediately; another two are the
        // terminal TRACE_ERROR/RUN_END reserve.
        self.events.reserve_exact(4);
        self.candidate_runs.reserve_exact(1);
        let id = u32::try_from(self.states.len()).ok()?;
        self.states.push(PoseState {
            state_id: id,
            slot_index,
            coordinates_angstrom: coordinates.iter().map(|p| [p.x, p.y, p.z]).collect(),
        });
        self.append_event(TrajectoryEventKind::RunStart, slot_index, 0, Some(id));
        self.append_event(TrajectoryEventKind::InitialState, slot_index, 0, Some(id));
        self.active = Some(ActiveRun {
            slot_index,
            observed_step_count: 0,
            last_committed_state_id: Some(id),
            final_evaluation_id: None,
            failure: None,
        });
        self.ensure_terminal_event_capacity();
        Some(id)
    }

    fn evaluation(
        &mut self,
        evaluated_state_id: Option<u32>,
        slot_index: usize,
        step_index: usize,
        phase: EvaluationPhase,
        energy_kcal_per_mol: Option<f64>,
        outcome: EvaluationOutcome,
    ) -> Option<u32> {
        if self.sealed || self.active.as_ref().map(|a| a.slot_index) != Some(slot_index) {
            return None;
        }
        if !self.reserve(
            0,
            1,
            0,
            1,
            0,
            size_of::<EvaluationObservation>() + size_of::<TrajectoryEvent>(),
        ) {
            return None;
        }
        let evaluation_id = u32::try_from(self.evaluations.len()).ok()?;
        self.evaluations.push(EvaluationObservation {
            evaluation_id,
            evaluated_state_id,
            slot_index,
            step_index,
            phase,
            energy_kcal_per_mol,
            outcome,
        });
        self.append_event(
            TrajectoryEventKind::Evaluation,
            slot_index,
            step_index,
            evaluated_state_id,
        );
        if phase == EvaluationPhase::Final {
            if let Some(active) = self.active.as_mut() {
                active.final_evaluation_id = Some(evaluation_id);
            }
        }
        self.ensure_terminal_event_capacity();
        Some(evaluation_id)
    }

    fn proposal(&mut self, slot_index: usize, step_index: usize, coordinates: &[Vec3]) -> Option<u32> {
        if self.sealed || self.active.as_ref().map(|a| a.slot_index) != Some(slot_index) {
            return None;
        }
        let extra = coordinates
            .len()
            .checked_mul(size_of::<[f64; 3]>())
            .and_then(|value| value.checked_add(size_of::<PoseState>()))?
            .checked_add(size_of::<TrajectoryEvent>())?;
        if !self.reserve(1, 0, 0, 1, 0, extra) {
            return None;
        }
        let id = u32::try_from(self.states.len()).ok()?;
        self.states.push(PoseState {
            state_id: id,
            slot_index,
            coordinates_angstrom: coordinates.iter().map(|p| [p.x, p.y, p.z]).collect(),
        });
        self.append_event(TrajectoryEventKind::Proposal, slot_index, step_index, Some(id));
        self.ensure_terminal_event_capacity();
        Some(id)
    }

    fn step(&mut self, observation: RefinementStepObservation) -> bool {
        if self.sealed || self.active.as_ref().map(|a| a.slot_index) != Some(observation.slot_index) {
            return false;
        }
        let (Some(_), Some(proposed), Some(committed), Some(evaluation)) = (
            observation.pre_state_id,
            observation.proposed_state_id,
            observation.committed_state_id,
            observation.evaluation_id,
        ) else {
            self.truncate("trajectory step observation is incomplete");
            return false;
        };
        let _ = proposed;
        let extra = size_of::<RefinementStepObservation>() + 2 * size_of::<TrajectoryEvent>();
        if !self.reserve(0, 0, 1, 2, 0, extra) {
            return false;
        }
        self.steps.push(observation.clone());
        self.append_event(
            TrajectoryEventKind::Decision,
            observation.slot_index,
            observation.step_index,
            Some(committed),
        );
        self.append_event(
            TrajectoryEventKind::StateCommit,
            observation.slot_index,
            observation.step_index,
            Some(committed),
        );
        if let Some(active) = self.active.as_mut() {
            active.observed_step_count = active.observed_step_count.saturating_add(1);
            active.last_committed_state_id = Some(committed);
        }
        let _ = evaluation;
        self.ensure_terminal_event_capacity();
        true
    }

    fn account_evaluator_calls(&mut self, count: usize) {
        self.actual_evaluator_calls = self.actual_evaluator_calls.saturating_add(count);
    }

    fn trial(&mut self, observation: BacktrackingTrialObservation) -> bool {
        if self.sealed {
            return false;
        }
        if self.trials.len() >= MAX_EVENTS {
            self.truncate("trajectory trial cap reached");
            return false;
        }
        self.trials.push(observation);
        true
    }

    fn finish(
        &mut self,
        state_id: Option<u32>,
        slot_index: usize,
        step_index: usize,
        final_evaluation_id: Option<u32>,
        failure: Option<FailureObservation>,
    ) {
        if self.sealed {
            return;
        }
        let Some(active_slot) = self.active.as_ref().map(|active| active.slot_index) else {
            return;
        };
        if active_slot != slot_index {
            self.truncate("candidate finish does not match the active run");
            return;
        }
        // `begin` reserved the terminal candidate-run slot and its RUN_END event.
        if self.candidate_runs.len().saturating_add(1) > MAX_CANDIDATE_RUNS
            || self.events.len().saturating_add(1) > MAX_EVENTS
        {
            self.truncate("trajectory terminal reserve exhausted");
            return;
        }
        let Some(active) = self.active.take() else {
            return;
        };
        let status = match &failure {
            Some(FailureObservation { kind: CandidateFailureKind::EvaluationFailed, .. }) => {
                CandidateRunStatus::EvaluationFailed
            }
            Some(FailureObservation { kind: CandidateFailureKind::InvalidProposal, .. }) => {
                CandidateRunStatus::InvalidProposal
            }
            Some(FailureObservation { kind: CandidateFailureKind::TraceTruncated, .. }) => {
                CandidateRunStatus::TraceTruncated
            }
            None => CandidateRunStatus::Succeeded,
        };
        self.push_candidate_run(CandidateRunObservation {
            slot_index,
            status,
            observed_step_count: active.observed_step_count,
            last_committed_state_id: state_id.or(active.last_committed_state_id),
            final_evaluation_id: final_evaluation_id.or(active.final_evaluation_id),
            failure,
        });
        self.append_event(TrajectoryEventKind::RunEnd, slot_index, step_index, state_id);
        self.ensure_terminal_event_capacity();
    }
}


pub const TRAJECTORY_SCHEMA_ID: &str = "betelgeuze.refinement_trajectory/1.0.0";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TrajectoryIdentity {
    pub search_input_sha256: Option<String>,
    pub search_config_sha256: Option<String>,
    pub evaluator_config_sha256: Option<String>,
    pub candidate_universe_sha256: Option<String>,
    pub source_manifest_sha256: Option<String>,
    pub production_receipt_sha256: Option<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TrajectoryAtomMapping {
    pub atom_count: usize,
    pub heavy_atom_indices: Vec<usize>,
}

impl Trajectory {
    /// Deterministic, dependency-free JSON envelope. The digest covers every
    /// field except `trajectory_sha256` itself.
    pub fn to_json(
        &self,
        identity: &TrajectoryIdentity,
        mapping: &TrajectoryAtomMapping,
    ) -> Result<String, crate::SearchError> {
        let body = self.body_json(identity, mapping)?;
        let total = body.len().checked_add(96).unwrap_or(usize::MAX);
        if total > MAX_TRACE_BYTES {
            return Err(crate::SearchError::new(
                crate::SearchErrorCode::AllocationOverflow,
                "trajectory JSON exceeds the 16 MiB trace cap",
            ));
        }
        let mut hasher = crate::sha256::Sha256::new();
        hasher.update(body.as_bytes());
        let digest = crate::allocation::hex32(&hasher.finalize());
        let mut out = String::with_capacity(body.len() + 96);
        out.push_str(&body[..body.len() - 1]);
        use std::fmt::Write as _;
        write!(out, ",\"trajectory_sha256\":\"{digest}\"}}").expect("String write cannot fail");
        Ok(out)
    }

    fn body_json(
        &self,
        identity: &TrajectoryIdentity,
        mapping: &TrajectoryAtomMapping,
    ) -> Result<String, crate::SearchError> {
        use std::fmt::Write as _;
        let mut out = String::new();
        out.push_str("{\"schema_id\":\"");
        out.push_str(TRAJECTORY_SCHEMA_ID);
        out.push_str("\",\"identity\":{");
        write_identity_field(&mut out, "search_input_sha256", &identity.search_input_sha256);
        out.push(',');
        write_identity_field(&mut out, "search_config_sha256", &identity.search_config_sha256);
        out.push(',');
        write_identity_field(&mut out, "evaluator_config_sha256", &identity.evaluator_config_sha256);
        out.push(',');
        write_identity_field(&mut out, "candidate_universe_sha256", &identity.candidate_universe_sha256);
        out.push(',');
        write_identity_field(&mut out, "source_manifest_sha256", &identity.source_manifest_sha256);
        out.push(',');
        write_identity_field(&mut out, "production_receipt_sha256", &identity.production_receipt_sha256);
        out.push_str("},\"units\":{\"coordinates\":\"angstrom\",\"energy_kcal_per_mol\":\"kcal/mol\",\"force_mean\":\"kcal/mol/angstrom\",\"torque_mean\":\"kcal/mol/per_radian\",\"translation\":\"angstrom\",\"rotation_vector\":\"radians\"}");
        write!(
            out,
            ",\"counts\":{{\"states\":{},\"evaluations\":{},\"events\":{},\"steps\":{},\"candidate_runs\":{},\"trials\":{},\"actual_evaluator_calls\":{}}}",
            self.states.len(),
            self.evaluations.len(),
            self.events.len(),
            self.steps.len(),
            self.candidate_runs.len(),
            self.trials.len(),
            self.actual_evaluator_calls
        )
        .expect("String write cannot fail");
        let initial_calls = self.candidate_runs.len();
        let accepted_trials = self.trials.iter().filter(|trial| trial.accepted).count();
        let rejected_evaluations = self
            .trials
            .iter()
            .filter(|trial| !trial.accepted && trial.trial_energy.is_some())
            .count();
        let trial_calls = accepted_trials + rejected_evaluations;
        let failures = self
            .evaluations
            .iter()
            .filter(|evaluation| evaluation.outcome != EvaluationOutcome::Success)
            .count();
        let accounting_complete = self.actual_evaluator_calls == initial_calls + trial_calls;
        write!(
            out,
            ",\"evaluator_accounting\":{{\"actual_evaluator_calls\":{},\"observed_evaluation_count\":{},\"initial_evaluator_calls\":{},\"trial_evaluator_calls\":{},\"accepted_trial_evaluations\":{},\"rejected_trial_evaluations\":{},\"evaluator_failures\":{},\"accounting_complete\":{}}}",
            self.actual_evaluator_calls,
            self.evaluations.len(),
            initial_calls,
            trial_calls,
            accepted_trials,
            rejected_evaluations,
            failures,
            if accounting_complete { "true" } else { "false" }
        )
        .expect("String write cannot fail");
        out.push_str(",\"atom_mapping\":{\"atom_count\":");
        write!(out, "{}", mapping.atom_count).expect("String write cannot fail");
        out.push_str(",\"heavy_atom_indices\":[");
        for (index, atom) in mapping.heavy_atom_indices.iter().enumerate() {
            if index != 0 {
                out.push(',');
            }
            write!(out, "{atom}").expect("String write cannot fail");
        }
        out.push_str("]}");
        out.push_str(",\"status\":\"");
        out.push_str(match self.status {
            TraceStatus::Complete => "Complete",
            TraceStatus::Truncated => "Truncated",
            TraceStatus::RecorderFailed => "RecorderFailed",
        });
        out.push_str("\",\"truncated_reason\":");
        match &self.truncated_reason {
            Some(reason) => {
                out.push('"');
                out.push_str(&json_escape(reason));
                out.push('"');
            }
            None => out.push_str("null"),
        }
        out.push_str(",\"candidate_runs\":[");
        for (index, run) in self.candidate_runs.iter().enumerate() {
            if index != 0 {
                out.push(',');
            }
            write!(
                out,
                "{{\"slot_index\":{},\"status\":\"{}\",\"observed_step_count\":{},\"last_committed_state_id\":",
                run.slot_index,
                candidate_status_label(run.status),
                run.observed_step_count
            )
            .expect("String write cannot fail");
            write_option_u32(&mut out, run.last_committed_state_id);
            out.push_str(",\"final_evaluation_id\":");
            write_option_u32(&mut out, run.final_evaluation_id);
            out.push_str(",\"failure\":");
            match &run.failure {
                Some(failure) => {
                    write!(
                        out,
                        "{{\"kind\":\"{}\",\"detail\":\"{}\"}}",
                        candidate_failure_label(failure.kind),
                        json_escape(&failure.detail)
                    )
                    .expect("String write cannot fail");
                }
                None => out.push_str("null"),
            }
            out.push('}');
        }
        out.push_str("],\"states\":[");
        for (index, state) in self.states.iter().enumerate() {
            if index != 0 {
                out.push(',');
            }
            write!(out, "{{\"state_id\":{},\"slot_index\":{},\"coordinates\":[", state.state_id, state.slot_index)
                .expect("String write cannot fail");
            for (coordinate_index, coordinate) in state.coordinates_angstrom.iter().enumerate() {
                if coordinate_index != 0 {
                    out.push(',');
                }
                out.push('[');
                write_json_float(&mut out, coordinate[0])?;
                out.push(',');
                write_json_float(&mut out, coordinate[1])?;
                out.push(',');
                write_json_float(&mut out, coordinate[2])?;
                out.push(']');
            }
            out.push_str("]}");
        }
        out.push_str("],\"evaluations\":[");
        for (index, evaluation) in self.evaluations.iter().enumerate() {
            if index != 0 {
                out.push(',');
            }
            write!(
                out,
                "{{\"evaluation_id\":{},\"evaluated_state_id\":",
                evaluation.evaluation_id
            )
            .expect("String write cannot fail");
            write_option_u32(&mut out, evaluation.evaluated_state_id);
            write!(
                out,
                ",\"slot_index\":{},\"step_index\":{},\"phase\":\"{}\",\"energy_kcal_per_mol\":",
                evaluation.slot_index,
                evaluation.step_index,
                match evaluation.phase {
                    EvaluationPhase::PreStep => "PreStep",
                    EvaluationPhase::Final => "Final",
                }
            )
            .expect("String write cannot fail");
            match evaluation.energy_kcal_per_mol {
                Some(value) => write_json_float(&mut out, value)?,
                None => out.push_str("null"),
            }
            write!(
                out,
                ",\"outcome\":\"{}\"}}",
                match evaluation.outcome {
                    EvaluationOutcome::Success => "Success",
                    EvaluationOutcome::EvaluatorFailure => "EvaluatorFailure",
                    EvaluationOutcome::NonFiniteEnergy => "NonFiniteEnergy",
                    EvaluationOutcome::NonFiniteForce => "NonFiniteForce",
                }
            )
            .expect("String write cannot fail");
        }
        out.push_str("],\"events\":[");
        for (index, event) in self.events.iter().enumerate() {
            if index != 0 {
                out.push(',');
            }
            write!(
                out,
                "{{\"sequence\":{},\"kind\":\"{}\",\"slot_index\":{},\"step_index\":{},\"state_id\":",
                event.sequence,
                event_label(event.kind),
                event.slot_index,
                event.step_index
            )
            .expect("String write cannot fail");
            write_option_u32(&mut out, event.state_id);
            out.push('}');
        }
        out.push_str("],\"steps\":[");
        for (index, step) in self.steps.iter().enumerate() {
            if index != 0 {
                out.push(',');
            }
            write!(
                out,
                "{{\"slot_index\":{},\"step_index\":{},\"evaluation_id\":",
                step.slot_index, step.step_index
            )
            .expect("String write cannot fail");
            write_option_u32(&mut out, step.evaluation_id);
            write!(out, ",\"decision\":\"{}\",\"pre_state_id\":", decision_label(step.decision))
                .expect("String write cannot fail");
            write_option_u32(&mut out, step.pre_state_id);
            out.push_str(",\"proposed_state_id\":");
            write_option_u32(&mut out, step.proposed_state_id);
            out.push_str(",\"committed_state_id\":");
            write_option_u32(&mut out, step.committed_state_id);
            for (name, value) in [
                ("force_mean", step.force_mean),
                ("torque_mean", step.torque_mean),
                ("translation", step.translation),
                ("rotation_vector", step.rotation_vector),
            ] {
                out.push_str(",\"");
                out.push_str(name);
                out.push_str("\":");
                match value {
                    Some(vector) => {
                        out.push('[');
                        write_json_float(&mut out, vector[0])?;
                        out.push(',');
                        write_json_float(&mut out, vector[1])?;
                        out.push(',');
                        write_json_float(&mut out, vector[2])?;
                        out.push(']');
                    }
                    None => out.push_str("null"),
                }
            }
            out.push_str(",\"error\":");
            match &step.error {
                Some(error) => {
                    out.push('"');
                    out.push_str(&json_escape(error));
                    out.push('"');
                }
                None => out.push_str("null"),
            }
            out.push('}');
        }
        // F01: close the "steps" array before the trials array is appended.
        out.push(']');
        write_trials_json(&mut out, &self.trials);
        out.push_str("}");
        Ok(out)
    }
}

fn write_trials_json(out: &mut String, trials: &[BacktrackingTrialObservation]) {
    use std::fmt::Write as _;
    out.push_str(",\"trials\":[");
    for (index, trial) in trials.iter().enumerate() {
        if index > 0 { out.push(','); }
        write!(out, "{{\"candidate_run_id\":{},\"slot_index\":{},\"step_index\":{},\"trial_index\":{},\"evaluator_call_index\":", trial.candidate_run_id, trial.slot_index, trial.step_index, trial.trial_index).expect("String write cannot fail");
        match trial.evaluator_call_index {
            Some(index) => write!(out, "{index}").expect("String write cannot fail"),
            None => out.push_str("null"),
        }
        out.push_str(",\"alpha\":");
        write_json_float(out, trial.alpha).expect("finite alpha");
        out.push_str(",\"energy_before\":");
        write_json_float(out, trial.energy_before).expect("finite energy");
        out.push_str(",\"trial_energy\":");
        match trial.trial_energy {
            Some(value) => write_json_float(out, value).expect("finite trial energy"),
            None => out.push_str("null"),
        }
        out.push_str(",\"accepted\":");
        out.push_str(if trial.accepted { "true" } else { "false" });
        out.push_str(",\"rejection_reason\":");
        match &trial.rejection_reason {
            Some(reason) => {
                out.push('"');
                out.push_str(&json_escape(reason));
                out.push('"');
            }
            None => out.push_str("null"),
        }
        write_coord_list(out, "base_coordinates", trial.base_coordinates.as_deref());
        write_coord_list(out, "trial_coordinates", trial.trial_coordinates.as_deref());
        write_coord_list(out, "force_vectors", trial.force_vectors.as_deref());
        write_vec3_option(out, "force_mean", trial.force_mean);
        write_vec3_option(out, "translation", trial.translation);
        write_vec3_option(out, "rotation_vector", trial.rotation_vector);
        write_vec3_option(out, "translation_proposed", trial.translation_proposed);
        write_vec3_option(out, "rotation_proposed", trial.rotation_proposed);
        write_bool_option(out, "translation_clipped", trial.translation_clipped);
        write_bool_option(out, "rotation_clipped", trial.rotation_clipped);
        out.push('}');
    }
    out.push(']');
}


fn write_coord_list(out: &mut String, name: &str, values: Option<&[[f64; 3]]>) {
    use std::fmt::Write as _;
    write!(out, ",\"{name}\":").expect("String write cannot fail");
    let Some(values) = values else { out.push_str("null"); return; };
    out.push('[');
    for (index, value) in values.iter().enumerate() {
        if index != 0 { out.push(','); }
        out.push('[');
        write_json_float(out, value[0]).expect("finite coordinate");
        out.push(',');
        write_json_float(out, value[1]).expect("finite coordinate");
        out.push(',');
        write_json_float(out, value[2]).expect("finite coordinate");
        out.push(']');
    }
    out.push(']');
}

fn write_vec3_option(out: &mut String, name: &str, value: Option<[f64; 3]>) {
    use std::fmt::Write as _;
    write!(out, ",\"{name}\":").expect("String write cannot fail");
    let Some(value) = value else { out.push_str("null"); return; };
    out.push('[');
    write_json_float(out, value[0]).expect("finite vector");
    out.push(',');
    write_json_float(out, value[1]).expect("finite vector");
    out.push(',');
    write_json_float(out, value[2]).expect("finite vector");
    out.push(']');
}


fn write_bool_option(out: &mut String, name: &str, value: Option<bool>) {
    use std::fmt::Write as _;
    write!(out, ",\"{name}\":").expect("String write cannot fail");
    match value { Some(v) => out.push_str(if v { "true" } else { "false" }), None => out.push_str("null") }
}

fn write_option_u32(out: &mut String, value: Option<u32>) {
    use std::fmt::Write as _;
    match value {
        Some(value) => write!(out, "{value}").expect("String write cannot fail"),
        None => out.push_str("null"),
    }
}

fn write_json_float(out: &mut String, value: f64) -> Result<(), crate::SearchError> {
    use std::fmt::Write as _;
    if !value.is_finite() {
        return Err(crate::SearchError::new(
            crate::SearchErrorCode::NonFiniteEvaluation,
            "trajectory serialization rejected a non-finite value",
        ));
    }
    let raw = format!("{value:?}");
    let Some(index) = raw.find('e') else {
        out.push_str(&raw);
        return Ok(());
    };
    let (mantissa, exponent) = raw.split_at(index);
    let exponent = &exponent[1..];
    let (sign, digits) = if let Some(rest) = exponent.strip_prefix('-') {
        ("-", rest)
    } else if let Some(rest) = exponent.strip_prefix('+') {
        ("+", rest)
    } else {
        ("+", exponent)
    };
    let digits = digits.trim_start_matches('0');
    let digits = if digits.is_empty() { "0" } else { digits };
    write!(out, "{mantissa}e{sign}{digits:0>2}").expect("String write cannot fail");
    Ok(())
}

fn json_escape(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for character in value.chars() {
        match character {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            control if control.is_control() => {
                use std::fmt::Write as _;
                write!(out, "\\u{:04x}", control as u32).expect("String write cannot fail");
            }
            other => out.push(other),
        }
    }
    out
}

fn candidate_status_label(status: CandidateRunStatus) -> &'static str {
    match status {
        CandidateRunStatus::Succeeded => "Succeeded",
        CandidateRunStatus::EvaluationFailed => "EvaluationFailed",
        CandidateRunStatus::InvalidProposal => "InvalidProposal",
        CandidateRunStatus::TraceTruncated => "TraceTruncated",
    }
}

fn candidate_failure_label(kind: CandidateFailureKind) -> &'static str {
    match kind {
        CandidateFailureKind::EvaluationFailed => "EvaluationFailed",
        CandidateFailureKind::InvalidProposal => "InvalidProposal",
        CandidateFailureKind::TraceTruncated => "TraceTruncated",
    }
}

fn event_label(kind: TrajectoryEventKind) -> &'static str {
    match kind {
        TrajectoryEventKind::RunStart => "RunStart",
        TrajectoryEventKind::InitialState => "InitialState",
        TrajectoryEventKind::Evaluation => "Evaluation",
        TrajectoryEventKind::Proposal => "Proposal",
        TrajectoryEventKind::Decision => "Decision",
        TrajectoryEventKind::StateCommit => "StateCommit",
        TrajectoryEventKind::TraceError => "TraceError",
        TrajectoryEventKind::RunEnd => "RunEnd",
    }
}

fn decision_label(decision: StepDecision) -> &'static str {
    match decision {
        StepDecision::CommitUnconditional => "CommitUnconditional",
        StepDecision::AcceptByObjective => "AcceptByObjective",
        StepDecision::RejectByObjective => "RejectByObjective",
        StepDecision::EvaluationFailed => "EvaluationFailed",
        StepDecision::InvalidProposal => "InvalidProposal",
    }
}


#[cfg(test)]
mod tests {
    use super::*;

    fn coords() -> Vec<Vec3> {
        vec![Vec3::new(0.0, 0.0, 0.0)]
    }

    #[test]
    fn terminal_event_budget_is_reserved_after_normal_cap() {
        let mut trajectory = Trajectory::default();
        for index in 0..(MAX_EVENTS - TERMINAL_EVENT_RESERVE) {
            assert!(trajectory
                .append_event(TrajectoryEventKind::Evaluation, 0, index, None)
                .is_some());
        }
        assert!(!trajectory.reserve(0, 0, 0, 1, 0, 0));
        assert!(trajectory.is_truncated());
    }

    #[test]
    fn state_cap_does_not_fabricate_state_zero() {
        let mut trajectory = Trajectory::default();
        for _ in 0..MAX_STATES {
            assert!(trajectory.push_state(0, &coords()).is_some());
        }
        assert!(trajectory.push_state(0, &coords()).is_none());
        assert!(trajectory.is_truncated());
        assert_eq!(trajectory.states.len(), MAX_STATES);
    }

    #[test]
    fn truncation_closes_only_the_active_run_and_seals() {
        use crate::trajectory::RefinementRecorder as _;
        let mut trajectory = Trajectory::default();
        assert!(trajectory.begin(0, &coords()).is_some());
        while trajectory.reserve(0, 0, 0, 1, 0, 0) {
            trajectory.append_event(TrajectoryEventKind::Evaluation, 0, 0, None);
        }
        assert!(trajectory.is_truncated());
        assert!(trajectory.begin(1, &coords()).is_none());
        trajectory.finish(None, 1, 0, None, None);
        assert_eq!(
            trajectory.events.iter().filter(|event| event.kind == TrajectoryEventKind::RunEnd).count(),
            1
        );
        assert_eq!(
            trajectory.events.iter().filter(|event| event.kind == TrajectoryEventKind::TraceError).count(),
            1
        );
        assert_eq!(trajectory.events.last().map(|event| event.kind), Some(TrajectoryEventKind::RunEnd));
        assert_eq!(trajectory.candidate_runs.len(), 1);
        assert_eq!(trajectory.candidate_runs[0].status, CandidateRunStatus::TraceTruncated);
    }

    #[test]
    fn normal_records_cannot_consume_the_terminal_memory_reserve() {
        let mut trajectory = Trajectory::default();
        trajectory.test_memory_limit = Some(1_000_000);
        assert!(trajectory.reserve(0, 0, 0, 0, 0, 0));
        trajectory.states.push(PoseState {
            state_id: 0,
            slot_index: 0,
            coordinates_angstrom: Vec::with_capacity(1_400_000),
        });
        assert!(trajectory.serialized_bytes().unwrap() < MAX_TRACE_BYTES);
        assert!(!trajectory.reserve(0, 0, 0, 0, 0, 0));
        assert!(trajectory.is_truncated());
    }

    #[test]
    fn byte_cap_preserves_terminal_bundle() {
        use crate::trajectory::RefinementRecorder as _;
        let mut trajectory = Trajectory::default();
        assert!(trajectory.begin(0, &coords()).is_some());
        let huge = vec![Vec3::new(1.0, 2.0, 3.0); 180_000];
        let mut step = 0;
        while trajectory.proposal(0, step, &huge).is_some() {
            step += 1;
        }
        assert!(trajectory.is_truncated());
        assert_eq!(
            trajectory.truncated_reason.as_deref(),
            Some("trajectory byte cap reached")
        );
        assert!(trajectory.is_truncated());
        assert_eq!(trajectory.truncated_reason.as_deref(), Some("trajectory byte cap reached"));
        assert_eq!(trajectory.events.iter().filter(|e| e.kind == TrajectoryEventKind::TraceError).count(), 1);
        assert_eq!(trajectory.events.iter().filter(|e| e.kind == TrajectoryEventKind::RunEnd).count(), 1);
        assert_eq!(trajectory.candidate_runs.len(), 1);
        assert_eq!(trajectory.candidate_runs[0].status, CandidateRunStatus::TraceTruncated);
        assert!(trajectory.memory_bytes().unwrap() <= MAX_RECORDER_MEMORY_BYTES);
    }

    #[test]
    fn memory_cap_preserves_terminal_capacity() {
        use crate::trajectory::RefinementRecorder as _;
        let mut trajectory = Trajectory::default();
        let limit = 2 * 1024 * 1024;
        trajectory.test_memory_limit = Some(limit);
        assert!(trajectory.begin(0, &coords()).is_some());
        assert!(trajectory.memory_bytes().unwrap() <= limit);
        let block = vec![Vec3::new(1.0, 2.0, 3.0); 40_000];
        let mut step = 0;
        while trajectory.proposal(0, step, &block).is_some() {
            assert!(trajectory.memory_bytes().unwrap() <= limit);
            assert!(trajectory.events.capacity() >= trajectory.events.len() + TERMINAL_EVENT_RESERVE);
            step += 1;
        }
        assert!(trajectory.is_truncated());
        assert_eq!(
            trajectory.truncated_reason.as_deref(),
            Some("trajectory recorder memory cap reached")
        );
        assert_eq!(trajectory.events.iter().filter(|e| e.kind == TrajectoryEventKind::TraceError).count(), 1);
        assert_eq!(trajectory.events.iter().filter(|e| e.kind == TrajectoryEventKind::RunEnd).count(), 1);
        assert_eq!(trajectory.candidate_runs.len(), 1);
        assert_eq!(trajectory.candidate_runs[0].status, CandidateRunStatus::TraceTruncated);
        assert!(trajectory.memory_bytes().unwrap() <= limit);
    }

    #[test]
    fn memory_cap_boundary_accepts_exact_and_rejects_over() {
        let mut trajectory = Trajectory::default();
        let base = trajectory
            .projected_memory_bytes(0, 0, 0, 0, 0, 0)
            .unwrap();
        trajectory.test_memory_limit = Some(base + 100);
        assert!(trajectory.reserve(0, 0, 0, 0, 0, 100));
        assert!(!trajectory.reserve(0, 0, 0, 0, 0, 101));
        assert!(trajectory.is_truncated());
    }

    #[test]
    fn unicode_diagnostic_stays_within_reserved_bytes() {
        let mut detail = String::from("한글🙂\u{0007}");
        while detail.len() <= MAX_ERROR_CHARS {
            detail.push('가');
        }
        let bounded = bounded_error(&detail);
        assert!(bounded.len() <= MAX_ERROR_CHARS);
        assert!(std::str::from_utf8(bounded.as_bytes()).is_ok());
        assert!(!bounded.is_empty());
        let mut trajectory = Trajectory::default();
        trajectory.truncate(&detail);
        assert!(trajectory.truncated_reason.as_ref().unwrap().len() <= MAX_ERROR_CHARS);
        let identity = TrajectoryIdentity {
            search_input_sha256: Some("11".repeat(32)),
            search_config_sha256: Some("22".repeat(32)),
            evaluator_config_sha256: Some("55".repeat(32)),
            candidate_universe_sha256: Some("33".repeat(32)),
            source_manifest_sha256: Some("44".repeat(32)),
            production_receipt_sha256: Some("66".repeat(32)),
        };
        let mapping = TrajectoryAtomMapping { atom_count: 2, heavy_atom_indices: vec![0] };
        let json = trajectory.to_json(&identity, &mapping).unwrap();
        assert!(json.is_char_boundary(json.len()));
    }

    #[test]
    fn finish_uses_the_terminal_candidate_run_slot() {
        use crate::trajectory::RefinementRecorder as _;
        let mut trajectory = Trajectory::default();
        assert!(trajectory.begin(0, &coords()).is_some());
        for slot in 0..(MAX_CANDIDATE_RUNS - 1) {
            trajectory.push_candidate_run(CandidateRunObservation {
                slot_index: slot,
                status: CandidateRunStatus::Succeeded,
                observed_step_count: 0,
                last_committed_state_id: Some(0),
                final_evaluation_id: Some(0),
                failure: None,
            });
        }
        assert_eq!(trajectory.candidate_runs.len(), MAX_CANDIDATE_RUNS - 1);
        trajectory.finish(Some(0), 0, 0, Some(0), None);
        assert_eq!(trajectory.candidate_runs.len(), MAX_CANDIDATE_RUNS);
        assert!(!trajectory.is_truncated());
    }

    #[test]
    fn truncation_after_steps_uses_the_active_local_step_index() {
        use crate::trajectory::RefinementRecorder as _;
        let mut trajectory = Trajectory::default();
        assert!(trajectory.begin(0, &coords()).is_some());
        let pre = trajectory
            .evaluation(Some(0), 0, 0, EvaluationPhase::PreStep, Some(-1.0), EvaluationOutcome::Success)
            .unwrap();
        let proposed = trajectory.proposal(0, 0, &coords()).unwrap();
        let committed = trajectory.proposal(0, 0, &coords()).unwrap();
        assert!(trajectory.step(RefinementStepObservation {
            slot_index: 0,
            step_index: 0,
            pre_state_id: Some(0),
            proposed_state_id: Some(proposed),
            committed_state_id: Some(committed),
            evaluation_id: Some(pre),
            decision: StepDecision::CommitUnconditional,
            force_mean: None,
            torque_mean: None,
            translation: None,
            rotation_vector: None,
            error: None,
        }));
        while trajectory.reserve(0, 0, 0, 1, 0, 0) {
            trajectory.append_event(TrajectoryEventKind::Evaluation, 0, 0, None);
        }
        assert!(trajectory.is_truncated());
        assert_eq!(trajectory.events.last().map(|event| event.kind), Some(TrajectoryEventKind::RunEnd));
        assert_eq!(trajectory.events.last().map(|event| event.step_index), Some(1));
    }

    #[test]
    fn prestep_evaluation_is_not_reported_as_the_final_evaluation() {
        use crate::trajectory::RefinementRecorder as _;
        let mut trajectory = Trajectory::default();
        assert!(trajectory.begin(0, &coords()).is_some());
        let pre = trajectory
            .evaluation(Some(0), 0, 0, EvaluationPhase::PreStep, Some(-1.0), EvaluationOutcome::Success)
            .unwrap();
        let proposed = trajectory.proposal(0, 0, &coords()).unwrap();
        let committed = trajectory.proposal(0, 0, &coords()).unwrap();
        assert!(trajectory.step(RefinementStepObservation {
            slot_index: 0,
            step_index: 0,
            pre_state_id: Some(0),
            proposed_state_id: Some(proposed),
            committed_state_id: Some(committed),
            evaluation_id: Some(pre),
            decision: StepDecision::CommitUnconditional,
            force_mean: None,
            torque_mean: None,
            translation: None,
            rotation_vector: None,
            error: None,
        }));
        trajectory.finish(
            Some(committed),
            0,
            1,
            None,
            Some(FailureObservation {
                kind: CandidateFailureKind::EvaluationFailed,
                detail: "final evaluation failed".to_string(),
            }),
        );
        assert_eq!(trajectory.candidate_runs.len(), 1);
        assert_eq!(trajectory.candidate_runs[0].status, CandidateRunStatus::EvaluationFailed);
        assert_eq!(trajectory.candidate_runs[0].final_evaluation_id, None);
    }

    #[test]
    fn finalize_marks_unfinished_active_run_truncated() {
        use crate::trajectory::RefinementRecorder as _;
        let mut trajectory = Trajectory::default();
        assert!(trajectory.begin(0, &coords()).is_some());
        trajectory.finalize();
        assert!(trajectory.is_truncated());
        assert_eq!(trajectory.candidate_runs.len(), 1);
        assert_eq!(trajectory.candidate_runs[0].status, CandidateRunStatus::TraceTruncated);
        assert_eq!(trajectory.events.last().map(|event| event.kind), Some(TrajectoryEventKind::RunEnd));
        assert_eq!(
            trajectory
                .events
                .iter()
                .filter(|event| event.kind == TrajectoryEventKind::TraceError)
                .count(),
            1
        );
        assert_eq!(
            trajectory
                .events
                .last()
                .map(|event| event.step_index),
            Some(0)
        );
    }

    #[test]
    fn json_envelope_is_deterministic_and_digest_binds_content() {
        use crate::trajectory::RefinementRecorder as _;
        let identity = TrajectoryIdentity {
            search_input_sha256: Some("11".repeat(32)),
            search_config_sha256: Some("22".repeat(32)),
            candidate_universe_sha256: Some("33".repeat(32)),
            source_manifest_sha256: Some("44".repeat(32)),
            evaluator_config_sha256: Some("55".repeat(32)),
            production_receipt_sha256: Some("66".repeat(32)),
        };
        let mapping = TrajectoryAtomMapping { atom_count: 2, heavy_atom_indices: vec![0] };
        let mut trajectory = Trajectory::default();
        assert!(trajectory.begin(0, &[Vec3::new(1.0, 2.0, 3.0), Vec3::new(4.0, 5.0, 6.0)]).is_some());
        trajectory.evaluation(Some(0), 0, 0, EvaluationPhase::Final, Some(-1.5), EvaluationOutcome::Success);
        trajectory.finish(Some(0), 0, 0, Some(0), None);
        trajectory.finalize();
        let first = trajectory.to_json(&identity, &mapping).unwrap();
        let second = trajectory.to_json(&identity, &mapping).unwrap();
        assert_eq!(first, second);
        assert!(first.starts_with("{\"schema_id\":\"betelgeuze.refinement_trajectory/1.0.0\""));
        assert!(first.contains("\"trajectory_sha256\":\""));
        assert!(first.contains("\"production_receipt_sha256\":\"66666666"));
        assert_eq!(first.len(), second.len());
        assert_eq!(first.matches("trajectory_sha256").count(), 1);
        let marker = ",\"trajectory_sha256\":\"";
        let index = first.find(marker).unwrap();
        let body = format!("{}{}", &first[..index], "}");
        let start = index + marker.len();
        let digest = &first[start..first.len() - 2];
        let mut hasher = crate::sha256::Sha256::new();
        hasher.update(body.as_bytes());
        assert_eq!(digest, crate::allocation::hex32(&hasher.finalize()));
        let mut changed = trajectory.clone();
        changed.states[0].coordinates_angstrom[0][0] = 9.0;
        let third = changed.to_json(&identity, &mapping).unwrap();
        assert_ne!(first, third);
        let mut bad = trajectory;
        bad.states[0].coordinates_angstrom[0][0] = f64::NAN;
        assert!(bad.to_json(&identity, &mapping).is_err());
    }

    #[test]
    fn runtime_cap_reservations_fail_closed() {
        let mut trajectory = Trajectory::default();
        assert!(!trajectory.reserve(MAX_STATES + 1, 0, 0, 0, 0, 0));
        assert!(trajectory.is_truncated());
        let mut trajectory = Trajectory::default();
        assert!(!trajectory.reserve(0, MAX_EVALUATIONS + 1, 0, 0, 0, 0));
        let mut trajectory = Trajectory::default();
        assert!(!trajectory.reserve(0, 0, MAX_STEPS + 1, 0, 0, 0));
        let mut trajectory = Trajectory::default();
        assert!(!trajectory.reserve(0, 0, 0, MAX_EVENTS, 0, 0));
        let mut trajectory = Trajectory::default();
        assert!(!trajectory.reserve(0, 0, 0, 0, MAX_CANDIDATE_RUNS + 1, 0));
    }

    #[test]
    fn admission_overflow_is_rejected() {
        let input = SearchInput {
            source_seed: [0; 32],
            ligand_atomic_numbers: Vec::new(),
            centroid_atom_indices: None,
            legacy_all_atom_centroid: true,
            ligand_atoms: vec![],
            ligand_anchors: vec![],
            receptor_atoms: vec![],
            surface_samples: vec![],
        };
        let config = SearchConfig {
            refinement_keep: usize::MAX,
            refinement_steps: 1,
            ..SearchConfig::default()
        };
        assert!(Trajectory::admission_error(&input, &config).is_some());
    }

    #[test]
    fn emit_cross_language_parity_fixture() {
        let zero = crate::Vec3::new(0.0, 0.0, 0.0);
        let one = crate::Vec3::new(1.0, -0.0, 2.5);
        let mut t = Trajectory::default();
        let s0 = t.begin(0, &[zero, zero]).expect("initial state");
        let e0 = t
            .evaluation(Some(s0), 0, 0, EvaluationPhase::PreStep, Some(1.25), EvaluationOutcome::Success)
            .expect("pre evaluation");
        let s1 = t.proposal(0, 0, &[one, one]).expect("proposal");
        let obs = RefinementStepObservation {
            slot_index: 0,
            step_index: 0,
            evaluation_id: Some(e0),
            decision: StepDecision::CommitUnconditional,
            pre_state_id: Some(s0),
            proposed_state_id: Some(s1),
            committed_state_id: Some(s1),
            force_mean: Some([1.0, 2.0, 0.0]),
            torque_mean: Some([0.0, 0.0, 2.0]),
            translation: Some([0.5, 0.0, 0.0]),
            rotation_vector: Some([0.0, 0.0, 0.25]),
            error: None,
        };
        assert!(t.step(obs));
        let e1 = t
            .evaluation(Some(s1), 0, 0, EvaluationPhase::Final, Some(1.5), EvaluationOutcome::Success)
            .expect("final evaluation");
        t.finish(Some(s1), 0, 1, Some(e1), None);
        t.finalize();
        let identity = TrajectoryIdentity {
            search_input_sha256: Some("11".repeat(32)),
            search_config_sha256: Some("22".repeat(32)),
            evaluator_config_sha256: Some("33".repeat(32)),
            candidate_universe_sha256: Some("44".repeat(32)),
            source_manifest_sha256: Some("55".repeat(32)),
            production_receipt_sha256: Some("66".repeat(32)),
        };
        let mapping = TrajectoryAtomMapping { atom_count: 2, heavy_atom_indices: vec![0] };
        let json = t.to_json(&identity, &mapping).expect("serialize");
        let path = std::path::Path::new("target/trajectory-parity-rust.json");
        std::fs::create_dir_all("target").expect("target dir");
        std::fs::write(path, json).expect("fixture write");
    }

    // ---- F01 parser-based regression (RED before fix, GREEN after) ----
    fn f01_identity() -> TrajectoryIdentity {
        TrajectoryIdentity {
            search_input_sha256: Some("11".repeat(32)),
            search_config_sha256: Some("22".repeat(32)),
            evaluator_config_sha256: Some("33".repeat(32)),
            candidate_universe_sha256: Some("44".repeat(32)),
            source_manifest_sha256: Some("55".repeat(32)),
            production_receipt_sha256: Some("66".repeat(32)),
        }
    }

    fn f01_fixture(steps: usize, trials: usize) -> String {
        use crate::trajectory::RefinementRecorder as _;
        let coords = [Vec3::new(0.0, 0.0, 0.0), Vec3::new(1.0, 0.0, 0.0)];
        let mut t = Trajectory::default();
        let mut state = t.begin(0, &coords).expect("begin");
        let mut last_eval = None;
        for k in 0..steps {
            let e = t
                .evaluation(Some(state), 0, k, EvaluationPhase::PreStep, Some(-(k as f64)), EvaluationOutcome::Success)
                .expect("evaluation");
            let proposed = t.proposal(0, k, &coords).expect("proposal");
            let committed = t.proposal(0, k, &coords).expect("commit");
            assert!(t.step(RefinementStepObservation {
                slot_index: 0,
                step_index: k,
                evaluation_id: Some(e),
                decision: StepDecision::CommitUnconditional,
                pre_state_id: Some(state),
                proposed_state_id: Some(proposed),
                committed_state_id: Some(committed),
                force_mean: Some([0.0, 0.0, 0.0]),
                torque_mean: Some([0.0, 0.0, 0.0]),
                translation: Some([0.0, 0.0, 0.0]),
                rotation_vector: Some([0.0, 0.0, 0.0]),
                error: None,
            }));
            state = committed;
            last_eval = Some(e);
        }
        for trial in 0..trials {
            assert!(t.trial(BacktrackingTrialObservation {
                candidate_run_id: 0,
                slot_index: 0,
                step_index: 0,
                trial_index: trial,
                alpha: 0.5,
                energy_before: -1.0,
                trial_energy: Some(-1.1),
                accepted: true,
                rejection_reason: None,
                evaluator_call_index: Some(trial),
                base_coordinates: None,
                trial_coordinates: None,
                force_vectors: None,
                force_mean: None,
                translation: None,
                rotation_vector: None,
                translation_proposed: None,
                rotation_proposed: None,
                translation_clipped: None,
                rotation_clipped: None,
            }));
        }
        t.finish(Some(state), 0, steps, last_eval, None);
        t.finalize();
        t.to_json(&f01_identity(), &TrajectoryAtomMapping { atom_count: 2, heavy_atom_indices: vec![0] })
            .expect("serialize")
    }

    fn f01_parse(json: &str) -> serde_json::Value {
        serde_json::from_str(json).unwrap_or_else(|error| {
            panic!("F01 invalid JSON: {error}; prefix={}", &json[..json.len().min(80)])
        })
    }

    #[test]
    fn f01_t01_zero_step_zero_trial_parses() {
        let v = f01_parse(&f01_fixture(0, 0));
        assert_eq!(v["steps"].as_array().expect("steps array").len(), 0);
        assert_eq!(v["trials"].as_array().expect("trials array").len(), 0);
    }

    #[test]
    fn f01_t02_one_step_zero_trial_parses() {
        let v = f01_parse(&f01_fixture(1, 0));
        assert_eq!(v["steps"].as_array().expect("steps array").len(), 1);
        assert_eq!(v["trials"].as_array().expect("trials array").len(), 0);
    }

    #[test]
    fn f01_t03_two_step_zero_trial_parses() {
        let v = f01_parse(&f01_fixture(2, 0));
        assert_eq!(v["steps"].as_array().expect("steps array").len(), 2);
        assert_eq!(v["trials"].as_array().expect("trials array").len(), 0);
    }

    #[test]
    fn f01_t04_two_step_one_trial_parses() {
        let v = f01_parse(&f01_fixture(2, 1));
        assert_eq!(v["steps"].as_array().expect("steps array").len(), 2);
        assert_eq!(v["trials"].as_array().expect("trials array").len(), 1);
    }

    #[test]
    fn f01_t05_multi_step_multi_trial_parses() {
        let v = f01_parse(&f01_fixture(3, 2));
        assert_eq!(v["steps"].as_array().expect("steps array").len(), 3);
        assert_eq!(v["trials"].as_array().expect("trials array").len(), 2);
        assert_eq!(v["steps"][0]["step_index"], 0);
        assert_eq!(v["steps"][2]["step_index"], 2);
    }

    #[test]
    fn f01_t06_native_digest_contract_after_fix() {
        let json = f01_fixture(2, 1);
        let v = f01_parse(&json);
        let digest = v["trajectory_sha256"].as_str().expect("digest string");
        let marker = ",\"trajectory_sha256\":\"";
        let index = json.find(marker).expect("digest marker");
        let body = format!("{}{}", &json[..index], "}");
        let mut hasher = crate::sha256::Sha256::new();
        hasher.update(body.as_bytes());
        assert_eq!(digest, crate::allocation::hex32(&hasher.finalize()));
    }
}
