//! Research-only per-sample target geometry (O24 Scope D S2A, rule R4).
//!
//! The rule is a pure, deterministic function of the receptor atom field, the
//! ligand anchor radius, the frozen margin and the frozen span cap. It never
//! reads an evaluator, a potential, or a force model: every quantity below is
//! Euclidean geometry in angstrom.
//!
//! R4 summary:
//! * `point_clearance` measures the smallest clearance of a point to every
//!   receptor atom, with the ligand anchor radius and the margin folded in.
//! * `project_to_clear` searches 26 fixed Fibonacci start directions; along each
//!   ray the first clearance-free point is found with bounded sphere tracing
//!   (<= 60 iterations, 0.35 A start offset). The feasible point that is closest
//!   to the surface sample wins; ties keep the earlier start direction.
//! * The pair stage keeps `u = unit(champion - surface)` fixed per endpoint and
//!   only searches the span along that direction on a 0.1 A grid that starts at
//!   the first clear segment and never moves closer than the champion. A pair is
//!   admitted only when the placed anchor-atom distance can be matched within the
//!   frozen dual-anchor tolerance.
//!
//! Nothing here is reachable while `SearchConfig::per_sample_target_geometry` is
//! false, which is the default and the only state used by product builds.

use crate::model::ReceptorAtom;
use crate::Vec3;

/// Number of fixed Fibonacci start directions used by the projection.
pub(crate) const STAR_COUNT: usize = 26;
/// Distance from the surface sample at which every start ray begins.
pub(crate) const START_OFFSET_ANGSTROM: f64 = 0.35;
/// Hard bound on the sphere-tracing iterations per start direction.
pub(crate) const MAX_ITERATIONS: usize = 60;
/// A clear interval shorter than this is a numerical bubble, not a placement.
pub(crate) const MIN_CLEAR_SEGMENT_ANGSTROM: f64 = 0.8;
/// Span grid step along the projected direction.
pub(crate) const SPAN_STEP_ANGSTROM: f64 = 0.1;
const CLEARANCE_EPSILON: f64 = 1.0e-9;

/// Outcome of the R4 geometry stage. Every variant is an explicit terminal
/// status; there is no silent fallback to the nominal penetrating target.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TargetStatus {
    TargetOk,
    NoFreePoint,
    RayBlocked,
    PairInfeasible,
    BudgetExceeded,
}

impl TargetStatus {
    #[must_use]
    pub const fn label(self) -> &'static str {
        match self {
            Self::TargetOk => "TARGET_OK",
            Self::NoFreePoint => "NO_FREE_POINT",
            Self::RayBlocked => "RAY_BLOCKED",
            Self::PairInfeasible => "PAIR_INFEASIBLE",
            Self::BudgetExceeded => "BUDGET_EXCEEDED",
        }
    }
}

/// One resolved endpoint of a dual-anchor placement.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Endpoint {
    /// Champion clearance-free point.
    pub champion: Vec3,
    /// `|champion - surface|`.
    pub displacement_angstrom: f64,
    /// Unit direction from the surface sample to the champion.
    pub direction: Vec3,
    /// Start of the first clearance-free segment along `direction`.
    pub first_clear_angstrom: f64,
}

/// Resolved pair targets plus the diagnostics the terminal ledger reports.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct DualTarget {
    pub primary: Vec3,
    pub secondary: Vec3,
    pub primary_displacement_angstrom: f64,
    pub secondary_displacement_angstrom: f64,
    pub residual_angstrom: f64,
    pub extra_shear_angstrom: f64,
}

/// Clearance of `point` to the receptor field with the ligand anchor radius and
/// the margin folded in: `min_i(|p - c_i| - (R_i + r_a + m))`. Non-negative
/// means the placed anchor atom clears every receptor atom by at least `m`.
#[must_use]
pub(crate) fn point_clearance(
    point: Vec3,
    receptor_atoms: &[ReceptorAtom],
    anchor_radius_angstrom: f64,
    margin_angstrom: f64,
) -> f64 {
    let mut best = f64::INFINITY;
    for atom in receptor_atoms {
        let gap = point.minus(atom.position_angstrom).norm()
            - (atom.vdw_radius_angstrom + anchor_radius_angstrom + margin_angstrom);
        if gap < best {
            best = gap;
        }
    }
    best
}

/// The fixed 26-direction Fibonacci start set. Deterministic and independent of
/// any random source.
#[must_use]
pub(crate) fn star_directions() -> [Vec3; STAR_COUNT] {
    let mut out = [Vec3::new(0.0, 0.0, 1.0); STAR_COUNT];
    let golden_angle = core::f64::consts::PI * (1.0 + 5.0f64.sqrt());
    for (index, slot) in out.iter_mut().enumerate() {
        let z = 1.0 - 2.0 * (index as f64 + 0.5) / STAR_COUNT as f64;
        let radius = (1.0 - z * z).max(0.0).sqrt();
        let phi = index as f64 * golden_angle;
        *slot = Vec3::new(radius * phi.cos(), radius * phi.sin(), z);
    }
    out
}

/// First clearance-free interval of the ray `surface + t * direction` whose
/// length is at least `MIN_CLEAR_SEGMENT_ANGSTROM`, bounded by `cap_angstrom`.
/// `direction` must be a unit vector.
#[must_use]
pub(crate) fn first_clear_segment(
    surface: Vec3,
    direction: Vec3,
    receptor_atoms: &[ReceptorAtom],
    anchor_radius_angstrom: f64,
    margin_angstrom: f64,
    cap_angstrom: f64,
) -> Option<(f64, f64)> {
    let mut intervals: Vec<(f64, f64)> = Vec::new();
    for atom in receptor_atoms {
        let radius = atom.vdw_radius_angstrom + anchor_radius_angstrom + margin_angstrom;
        let relative = atom.position_angstrom.minus(surface);
        let projection = relative.dot(direction);
        let perpendicular_squared = relative.norm_squared() - projection * projection;
        let discriminant = radius * radius - perpendicular_squared;
        if discriminant <= 0.0 {
            continue;
        }
        let offset = discriminant.sqrt();
        let entry = projection - offset;
        let exit = projection + offset;
        if exit <= 0.0 || entry >= cap_angstrom {
            continue;
        }
        intervals.push((entry.max(0.0), exit.min(cap_angstrom)));
    }
    if intervals.is_empty() {
        return (cap_angstrom >= MIN_CLEAR_SEGMENT_ANGSTROM).then_some((0.0, cap_angstrom));
    }
    intervals.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(core::cmp::Ordering::Equal));
    let mut cursor = 0.0f64;
    let mut merged_end = -1.0f64;
    let mut any = false;
    for (entry, exit) in intervals {
        if !any {
            if entry >= MIN_CLEAR_SEGMENT_ANGSTROM {
                return Some((0.0, entry));
            }
            cursor = exit;
            merged_end = exit;
            any = true;
        } else if entry > merged_end {
            if entry - cursor >= MIN_CLEAR_SEGMENT_ANGSTROM {
                return Some((cursor, entry));
            }
            cursor = entry;
            merged_end = exit;
        } else {
            merged_end = merged_end.max(exit);
        }
    }
    if cap_angstrom - cursor >= MIN_CLEAR_SEGMENT_ANGSTROM {
        return Some((cursor, cap_angstrom));
    }
    None
}

/// Sphere-trace one start direction and return the first clearance-free point.
fn trace_start(
    surface: Vec3,
    start_direction: Vec3,
    receptor_atoms: &[ReceptorAtom],
    anchor_radius_angstrom: f64,
    margin_angstrom: f64,
    cap_angstrom: f64,
) -> Option<(Vec3, f64)> {
    let mut point = surface.plus(start_direction.scale(START_OFFSET_ANGSTROM));
    if point.minus(surface).norm() > cap_angstrom + CLEARANCE_EPSILON {
        return None;
    }
    for _ in 0..MAX_ITERATIONS {
        let clearance = point_clearance(point, receptor_atoms, anchor_radius_angstrom, margin_angstrom);
        if clearance >= -CLEARANCE_EPSILON {
            let offset = point.minus(surface);
            return Some((point, offset.norm()));
        }
        let mut best: Option<(f64, usize)> = None;
        for (index, atom) in receptor_atoms.iter().enumerate() {
            let value = point.minus(atom.position_angstrom).norm()
                - (atom.vdw_radius_angstrom + anchor_radius_angstrom + margin_angstrom);
            if best.map_or(true, |(current, _)| value < current) {
                best = Some((value, index));
            }
        }
        let Some((gap, index)) = best else {
            return None;
        };
        let atom = receptor_atoms[index];
        let delta = point.minus(atom.position_angstrom);
        let length = delta.norm();
        if length <= CLEARANCE_EPSILON {
            return None;
        }
        point = point.plus(delta.scale(-gap / length));
        if point.minus(surface).norm() > cap_angstrom + CLEARANCE_EPSILON {
            return None;
        }
    }
    None
}

/// Resolve the champion target for one surface sample / anchor radius pair.
///
/// Returns `TargetStatus::NoFreePoint` when no start direction reaches a
/// clearance-free point within the cap and `TargetStatus::RayBlocked` when the
/// champion exists but its own ray has no usable clear segment.
pub(crate) fn project_endpoint(
    surface: Vec3,
    receptor_atoms: &[ReceptorAtom],
    anchor_radius_angstrom: f64,
    margin_angstrom: f64,
    cap_angstrom: f64,
) -> Result<Endpoint, TargetStatus> {
    let mut best: Option<(Vec3, f64)> = None;
    for start in star_directions() {
        if let Some((point, displacement)) = trace_start(
            surface,
            start,
            receptor_atoms,
            anchor_radius_angstrom,
            margin_angstrom,
            cap_angstrom,
        ) {
            if best.map_or(true, |(_, current)| displacement < current) {
                best = Some((point, displacement));
            }
        }
    }
    let Some((champion, displacement)) = best else {
        return Err(TargetStatus::NoFreePoint);
    };
    if displacement <= CLEARANCE_EPSILON {
        return Err(TargetStatus::NoFreePoint);
    }
    let direction = champion.minus(surface).scale(1.0 / displacement);
    let Some((first_clear, _)) = first_clear_segment(
        surface,
        direction,
        receptor_atoms,
        anchor_radius_angstrom,
        margin_angstrom,
        cap_angstrom,
    ) else {
        return Err(TargetStatus::RayBlocked);
    };
    Ok(Endpoint {
        champion,
        displacement_angstrom: displacement,
        direction,
        first_clear_angstrom: first_clear,
    })
}

/// Pair-coordinated span search (R4 R5-off). Both endpoints keep their champion
/// direction; only the span along it is searched, on a 0.1 A grid aligned to the
/// first clear segment and floored at the champion displacement.
pub(crate) fn coordinate_pair(
    primary_surface: Vec3,
    primary: &Endpoint,
    secondary_surface: Vec3,
    secondary: &Endpoint,
    ligand_distance_angstrom: f64,
    cap_angstrom: f64,
    tolerance_angstrom: f64,
) -> Result<DualTarget, TargetStatus> {
    let span_count = |first_clear: f64| -> usize {
        (((cap_angstrom - first_clear) / SPAN_STEP_ANGSTROM) + CLEARANCE_EPSILON)
            .max(0.0)
            .floor() as usize
    };
    let primary_count = span_count(primary.first_clear_angstrom);
    let secondary_count = span_count(secondary.first_clear_angstrom);
    let mut primary_spans: Vec<f64> = Vec::new();
    for index in 0..=primary_count {
        let t = (primary.first_clear_angstrom + index as f64 * SPAN_STEP_ANGSTROM).min(cap_angstrom);
        if t + CLEARANCE_EPSILON >= primary.displacement_angstrom {
            primary_spans.push(t);
        }
    }
    let mut secondary_spans: Vec<f64> = Vec::new();
    for index in 0..=secondary_count {
        let t = (secondary.first_clear_angstrom + index as f64 * SPAN_STEP_ANGSTROM).min(cap_angstrom);
        if t + CLEARANCE_EPSILON >= secondary.displacement_angstrom {
            secondary_spans.push(t);
        }
    }
    if primary_spans.is_empty() || secondary_spans.is_empty() {
        return Err(TargetStatus::PairInfeasible);
    }
    let mut best: Option<(f64, f64, f64)> = None;
    for &ta in &primary_spans {
        let point_a = primary_surface.plus(primary.direction.scale(ta));
        for &tb in &secondary_spans {
            let point_b = secondary_surface.plus(secondary.direction.scale(tb));
            let residual = (point_a.minus(point_b).norm() - ligand_distance_angstrom).abs();
            if best.map_or(true, |(current, current_ta, current_tb)| {
                residual < current
                    || (residual == current && (ta < current_ta || (ta == current_ta && tb < current_tb)))
            }) {
                best = Some((residual, ta, tb));
            }
        }
    }
    let Some((residual, ta, tb)) = best else {
        return Err(TargetStatus::PairInfeasible);
    };
    if !(residual <= tolerance_angstrom) {
        return Err(TargetStatus::PairInfeasible);
    }
    Ok(DualTarget {
        primary: primary_surface.plus(primary.direction.scale(ta)),
        secondary: secondary_surface.plus(secondary.direction.scale(tb)),
        primary_displacement_angstrom: ta,
        secondary_displacement_angstrom: tb,
        residual_angstrom: residual,
        extra_shear_angstrom: (ta - primary.displacement_angstrom) + (tb - secondary.displacement_angstrom),
    })
}

/// Per-combination diagnostics reported by the native geometry ledger when the
/// research flag is enabled. Unavailable numeric fields are NaN so the value is
/// distinguishable from a legitimate zero.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct DualTargetDiagnostics {
    pub status: &'static str,
    pub residual_angstrom: f64,
    pub extra_shear_angstrom: f64,
    pub primary_displacement_angstrom: f64,
    pub secondary_displacement_angstrom: f64,
}

/// Resolution diagnostics for one dual-anchor combination.
#[must_use]
pub fn diagnose_dual(
    input: &crate::model::SearchInput,
    config: &crate::model::SearchConfig,
    primary: crate::anchors::AnchorPair,
    secondary: crate::anchors::AnchorPair,
) -> DualTargetDiagnostics {
    match crate::anchors::per_sample_dual_target(input, config, primary, secondary) {
        Ok(target) => DualTargetDiagnostics {
            status: TargetStatus::TargetOk.label(),
            residual_angstrom: target.residual_angstrom,
            extra_shear_angstrom: target.extra_shear_angstrom,
            primary_displacement_angstrom: target.primary_displacement_angstrom,
            secondary_displacement_angstrom: target.secondary_displacement_angstrom,
        },
        Err(status) => DualTargetDiagnostics {
            status: status.label(),
            residual_angstrom: f64::NAN,
            extra_shear_angstrom: f64::NAN,
            primary_displacement_angstrom: f64::NAN,
            secondary_displacement_angstrom: f64::NAN,
        },
    }
}
