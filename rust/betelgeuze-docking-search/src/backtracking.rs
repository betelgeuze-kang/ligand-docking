//! Research-only monotone backtracking acceptance policy.
//!
//! The production refinement path is unchanged. The policy core is the single
//! place that decides whether a trial is accepted; callers provide the rigid
//! proposal and the evaluator.

/// Policy for a single local refinement run.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct BacktrackingPolicy {
    pub initial_alpha: f64,
    pub backtracking_factor: f64,
    pub max_trials_per_step: usize,
    pub max_steps: usize,
}

impl Default for BacktrackingPolicy {
    fn default() -> Self {
        Self {
            initial_alpha: 1.0,
            backtracking_factor: 0.5,
            max_trials_per_step: 5,
            max_steps: 12,
        }
    }
}

impl BacktrackingPolicy {
    /// Maximum evaluator calls including the initial accepted-state evaluation.
    #[must_use]
    pub fn maximum_evaluator_calls(&self) -> usize {
        1usize.saturating_add(self.max_steps.saturating_mul(self.max_trials_per_step))
    }

    /// Validate externally supplied policy values before admission.
    pub fn validate(&self) -> Result<(), String> {
        if !self.initial_alpha.is_finite() || self.initial_alpha <= 0.0 || self.initial_alpha > 1.0 {
            return Err("initial_alpha must be finite and in (0, 1]".to_string());
        }
        if !self.backtracking_factor.is_finite()
            || self.backtracking_factor <= 0.0
            || self.backtracking_factor >= 1.0
        {
            return Err("backtracking_factor must be finite and in (0, 1)".to_string());
        }
        if self.max_trials_per_step == 0 || self.max_steps == 0 {
            return Err("max_trials_per_step and max_steps must be non-zero".to_string());
        }
        self.max_steps
            .checked_mul(self.max_trials_per_step)
            .and_then(|v| v.checked_add(1))
            .ok_or_else(|| "evaluator budget overflowed".to_string())?;
        Ok(())
    }
}

/// Accepted state: pose, energy and evaluator payload travel together.
#[derive(Clone, Debug, PartialEq)]
pub struct EvaluatedState<P, D> {
    pub pose: P,
    pub energy: f64,
    pub data: D,
}

/// One trial evaluated by the policy.
#[derive(Clone, Debug, PartialEq)]
pub struct BacktrackingTrial {
    pub step: usize,
    pub trial: usize,
    /// 1-based evaluator call that produced this trial, or None when the
    /// proposal was invalid and no evaluator call occurred.
    pub evaluator_call_index: Option<usize>,
    pub alpha: f64,
    pub energy_before: f64,
    pub energy: Option<f64>,
    pub accepted: bool,
    pub rejection: Option<String>,
}

/// Why the policy stopped.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BacktrackingStopReason {
    StepBudget,
    TrialsExhausted,
    EvaluatorFailure,
}

/// Trial evaluation error. Recoverable errors reject the trial; fatal errors
/// stop the candidate and are propagated as `EvaluatorFailure`.
#[derive(Clone, Debug, PartialEq)]
pub enum TrialFailure {
    Recoverable(String),
    Fatal(String),
}

/// Result of a backtracking run.
#[derive(Clone, Debug, PartialEq)]
pub struct BacktrackingResult<P, D> {
    pub state: EvaluatedState<P, D>,
    pub accepted: Vec<EvaluatedState<P, D>>,
    pub accepted_steps: usize,
    pub evaluator_calls: usize,
    pub trials: Vec<BacktrackingTrial>,
    pub stop_reason: BacktrackingStopReason,
    pub error: Option<String>,
}

impl<P, D> BacktrackingResult<P, D> {
    #[must_use]
    pub fn pose(&self) -> &P {
        &self.state.pose
    }

    #[must_use]
    pub fn energy(&self) -> f64 {
        self.state.energy
    }
}

/// Run monotone backtracking over an evaluated state.
///
/// `propose` returns `None` when the rigid proposal itself is invalid; that
/// trial is rejected without an evaluator call. `evaluate` returns the trial
/// energy and the payload that must be committed together with an accepted
/// pose.
pub fn run_evaluated<P, D, F, E>(
    initial: EvaluatedState<P, D>,
    policy: BacktrackingPolicy,
    mut propose: F,
    mut evaluate: E,
) -> Result<BacktrackingResult<P, D>, String>
where
    P: Clone,
    D: Clone,
    F: FnMut(&EvaluatedState<P, D>, f64) -> Option<P>,
    E: FnMut(&P) -> Result<(f64, D), TrialFailure>,
{
    policy.validate()?;
    let mut accepted_states = vec![initial.clone()];
    let mut state = initial;
    let mut calls = 1usize;
    let mut accepted_steps = 0usize;
    let mut trials = Vec::new();
    let mut stop = BacktrackingStopReason::StepBudget;
    let mut error = None;
    let max_calls = policy.maximum_evaluator_calls();
    'steps: for step in 0..policy.max_steps {
        let mut alpha = policy.initial_alpha;
        let mut accepted = false;
        for trial in 0..policy.max_trials_per_step {
            if calls >= max_calls {
                stop = BacktrackingStopReason::StepBudget;
                break 'steps;
            }
            let Some(pose) = propose(&state, alpha) else {
                trials.push(BacktrackingTrial {
                    step,
                    trial,
                    evaluator_call_index: None,
                    alpha,
                    energy_before: state.energy,
                    energy: None,
                    accepted: false,
                    rejection: Some("invalid proposal".to_string()),
                });
                alpha *= policy.backtracking_factor;
                continue;
            };
            calls += 1;
            match evaluate(&pose) {
                Ok((energy, data)) if energy.is_finite() && energy <= state.energy => {
                    let energy_before = state.energy;
                    state = EvaluatedState { pose, energy, data };
                    accepted_states.push(state.clone());
                    trials.push(BacktrackingTrial {
                        step,
                        trial,
                        evaluator_call_index: Some(calls),
                        alpha,
                        energy_before,
                        energy: Some(energy),
                        accepted: true,
                        rejection: None,
                    });
                    accepted = true;
                    break;
                }
                Ok((energy, _)) => {
                    trials.push(BacktrackingTrial {
                        step,
                        trial,
                        evaluator_call_index: Some(calls),
                        alpha,
                        energy_before: state.energy,
                        energy: energy.is_finite().then_some(energy),
                        accepted: false,
                        rejection: Some(if energy.is_finite() {
                            "energy increased".to_string()
                        } else {
                            "non-finite energy".to_string()
                        }),
                    });
                }
                Err(TrialFailure::Recoverable(reason)) => {
                    trials.push(BacktrackingTrial {
                        step,
                        trial,
                        evaluator_call_index: Some(calls),
                        alpha,
                        energy_before: state.energy,
                        energy: None,
                        accepted: false,
                        rejection: Some(reason),
                    });
                }
                Err(TrialFailure::Fatal(reason)) => {
                    trials.push(BacktrackingTrial {
                        step,
                        trial,
                        evaluator_call_index: Some(calls),
                        alpha,
                        energy_before: state.energy,
                        energy: None,
                        accepted: false,
                        rejection: Some(reason.clone()),
                    });
                    error = Some(reason);
                    stop = BacktrackingStopReason::EvaluatorFailure;
                    break 'steps;
                }
            }
            alpha *= policy.backtracking_factor;
        }
        if !accepted {
            stop = BacktrackingStopReason::TrialsExhausted;
            break;
        }
        accepted_steps += 1;
    }
    Ok(BacktrackingResult {
        state,
        accepted: accepted_states,
        accepted_steps,
        evaluator_calls: calls,
        trials,
        stop_reason: stop,
        error,
    })
}

/// Simple scalar wrapper used by the policy unit tests.
pub fn run<P, E, F>(
    initial_pose: P,
    initial_energy: f64,
    policy: BacktrackingPolicy,
    mut propose: F,
    mut evaluate: E,
) -> BacktrackingResult<P, ()>
where
    P: Clone,
    F: FnMut(&P, f64) -> P,
    E: FnMut(&P) -> Result<f64, String>,
{
    let initial = EvaluatedState { pose: initial_pose, energy: initial_energy, data: () };
    run_evaluated(
        initial,
        policy,
        |state, alpha| Some(propose(&state.pose, alpha)),
        |pose| {
            evaluate(pose)
                .map(|energy| (energy, ()))
                .map_err(TrialFailure::Fatal)
        },
    )
    .expect("default policy is valid")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Quaternion, Vec3};

    fn quadratic(x: f64) -> f64 {
        (x - 1.0) * (x - 1.0)
    }

    #[test]
    fn u01_energy_is_monotone_non_increasing() {
        let result = run(-5.0, quadratic(-5.0), BacktrackingPolicy::default(), |x, a| x + a, |x| Ok(quadratic(*x)));
        assert!(result.energy() <= quadratic(-5.0));
        let mut last = quadratic(-5.0);
        for trial in result.trials.iter().filter(|t| t.accepted) {
            assert!(trial.energy.unwrap() <= last);
            last = trial.energy.unwrap();
        }
    }

    #[test]
    fn u02_backtracking_shrinks_an_overshooting_step() {
        let result = run(-5.0, quadratic(-5.0), BacktrackingPolicy::default(), |x, a| x + a * 40.0, |x| Ok(quadratic(*x)));
        assert!(result.trials.iter().any(|t| t.alpha < 1.0 && t.accepted));
        assert!(result.energy() < quadratic(-5.0));
    }

    #[test]
    fn u03_translation_only_direction_is_preserved() {
        let result = run(Vec3::new(0.0, 0.0, 0.0), 1.0, BacktrackingPolicy::default(), |p, a| p.plus(Vec3::new(a, 0.0, 0.0)), |p| Ok(1.0 - p.x - 1.0));
        assert!(result.pose().x > 0.0);
    }

    #[test]
    fn u04_rotation_only_direction_is_preserved() {
        let result = run(Vec3::new(1.0, 0.0, 0.0), 0.0, BacktrackingPolicy::default(), |p, a| {
            let qa = Quaternion::from_rotation_vector(Vec3::new(0.0, 0.0, 0.1 * a)).unwrap();
            qa.rotate(*p)
        }, |p| Ok(-p.y));
        assert!(result.pose().y > 0.0);
    }

    #[test]
    fn u05_coupled_translation_rotation_accepts_and_reduces() {
        let result = run(0.0, 1.0, BacktrackingPolicy::default(), |x, a| x + a, |x| Ok(0.5 * (x * x) + 0.5 * x));
        assert!(result.energy() <= 1.0);
        assert!(result.accepted_steps > 0);
    }

    #[test]
    fn u06_all_trials_worse_preserves_the_pose() {
        let result = run(0.0, 0.0, BacktrackingPolicy::default(), |x, a| x - a, |x| Ok(-*x));
        assert_eq!(*result.pose(), 0.0);
        assert_eq!(result.energy(), 0.0);
        assert_eq!(result.stop_reason, BacktrackingStopReason::TrialsExhausted);
    }

    #[test]
    fn u07_non_finite_trial_is_rejected_without_state_pollution() {
        let result = run(0.0, 0.0, BacktrackingPolicy::default(), |x, a| x + a, |x| if *x == 0.0 { Ok(0.0) } else { Err("non-finite".to_string()) });
        assert_eq!(*result.pose(), 0.0);
        assert_eq!(result.trials.len(), 1);
        assert_eq!(result.stop_reason, BacktrackingStopReason::EvaluatorFailure);
    }

    #[test]
    fn u08_zero_gradient_does_not_move() {
        let result = run(3.0, 1.0, BacktrackingPolicy::default(), |x, _a| *x, |_| Ok(1.0));
        assert_eq!(*result.pose(), 3.0);
        assert_eq!(result.energy(), 1.0);
    }

    #[test]
    fn u09_evaluator_call_cap_is_enforced() {
        let policy = BacktrackingPolicy::default();
        let result = run(0.0, 0.0, policy, |x, a| x - a, |x| Ok(-*x));
        assert_eq!(policy.maximum_evaluator_calls(), 61);
        assert!(result.evaluator_calls <= 61);
        assert_eq!(result.evaluator_calls, 6);
    }

    #[test]
    fn u11_rigid_body_distance_is_preserved() {
        let a = Vec3::new(0.0, 0.0, 0.0);
        let b = Vec3::new(1.0, 0.0, 0.0);
        let q = Quaternion::from_rotation_vector(Vec3::new(0.1, 0.2, 0.3)).unwrap();
        let t = Vec3::new(0.5, -0.2, 0.1);
        let a2 = q.rotate(a).plus(t);
        let b2 = q.rotate(b).plus(t);
        assert!((b.minus(a).norm() - b2.minus(a2).norm()).abs() < 1e-12);
    }

    #[test]
    fn u12_trials_and_stop_reason_are_distinguished() {
        let result = run(0.0, 0.0, BacktrackingPolicy::default(), |x, a| x - a, |x| Ok(-*x));
        assert!(result.trials.iter().all(|t| !t.accepted));
        assert_eq!(result.stop_reason, BacktrackingStopReason::TrialsExhausted);
    }

    #[test]
    fn policy_rejects_invalid_values() {
        let mut p = BacktrackingPolicy::default();
        p.initial_alpha = f64::NAN;
        assert!(p.validate().is_err());
        let mut p = BacktrackingPolicy::default();
        p.backtracking_factor = 1.0;
        assert!(p.validate().is_err());
    }

    #[test]
    fn fatal_trial_error_stops_and_is_not_a_rejection() {
        let result = run(0.0, 0.0, BacktrackingPolicy::default(), |x, a| x + a, |_| Err("boom".to_string()));
        assert_eq!(result.stop_reason, BacktrackingStopReason::EvaluatorFailure);
        assert_eq!(result.error.as_deref(), Some("boom"));
        assert_eq!(result.evaluator_calls, 2);
    }
}
