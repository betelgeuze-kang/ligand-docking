use crate::geometry::centroid;
use crate::model::{ReceptorAtom, SearchConfig, SearchInput};
use crate::surface::Candidate;
use crate::{SearchError, SearchErrorCode};

/// Research-only observation counters for the selection-only A2 entry.
///
/// Every field is incremented by the loop it names. No field is inferred from
/// arithmetic outside the loop; `selector_pair_checks_total` is the checked sum
/// of the selector-stage pair counters observed in those loops.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct SelectionCounters {
    pub coarse_candidates_scored: u64,
    pub coarse_ligand_atom_ops: u64,
    pub coarse_receptor_overlap_checks: u64,
    pub detailed_candidates_scored: u64,
    pub detailed_atom_pair_checks: u64,
    pub placement_pair_checks: u64,
    pub placement_attempts: u64,
    pub placement_transforms: u64,
    pub placement_successes: u64,
    pub placement_failures: u64,
    pub selector_pair_checks_total: u64,
}

impl SelectionCounters {
    /// Fill the total from the observed selector-stage pair counters.
    pub(crate) fn seal_selector_total(&mut self) -> Result<(), SearchError> {
        self.selector_pair_checks_total = self
            .coarse_receptor_overlap_checks
            .checked_add(self.detailed_atom_pair_checks)
            .ok_or_else(|| {
                SearchError::new(
                    SearchErrorCode::AllocationOverflow,
                    "selection selector pair total overflowed",
                )
            })?;
        Ok(())
    }
}

/// Research-only pair-evaluation capacity reservation.
///
/// The admission record for A2 leaves the numeric cap unratified (`value: null`,
/// "reject, not admitted"). The API therefore takes an explicit `Option<u64>`
/// and rejects `None`; it never invents a cap. Reservation happens before the
/// work it covers, so an excess request fails closed instead of truncating or
/// retrying.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct SelectionCap {
    limit: u64,
    reserved: u64,
}

impl SelectionCap {
    pub(crate) fn new(limit: u64) -> Result<Self, SearchError> {
        if limit == 0 {
            return Err(SearchError::new(
                SearchErrorCode::InvalidConfiguration,
                "selection pair cap must be positive",
            ));
        }
        Ok(Self { limit, reserved: 0 })
    }

    pub(crate) fn reserve(&mut self, amount: u64) -> Result<(), SearchError> {
        let reserved = self.reserved.checked_add(amount).ok_or_else(|| {
            SearchError::new(
                SearchErrorCode::AllocationOverflow,
                "selection pair reservation overflowed",
            )
        })?;
        if reserved > self.limit {
            return Err(SearchError::new(
                SearchErrorCode::CompositeWorkLimit,
                format!(
                    "selection pair reservation {reserved} exceeds admitted cap {}",
                    self.limit
                ),
            ));
        }
        self.reserved = reserved;
        Ok(())
    }

    pub(crate) fn reserved(&self) -> u64 {
        self.reserved
    }
}

fn score_from_overlap(candidate: &Candidate, config: &SearchConfig, maximum_overlap: f64) -> f64 {
    let fit_penalty =
        candidate.anchor_fit_rmsd_angstrom / config.dual_anchor_distance_tolerance_angstrom;
    (1.0 - candidate.anchor_alignment_cosine)
        + fit_penalty * fit_penalty
        + config.coarse_clash_weight * maximum_overlap * maximum_overlap
}

pub(crate) fn coarse_select(
    candidates: &mut [Candidate],
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<Vec<usize>, SearchError> {
    for candidate in &mut *candidates {
        let center = centroid(&candidate.coordinates_angstrom);
        let ligand_extent = candidate
            .coordinates_angstrom
            .iter()
            .zip(&input.ligand_atoms)
            .map(|(position, atom)| position.minus(center).norm() + atom.vdw_radius_angstrom)
            .fold(0.0, f64::max);
        let maximum_overlap = input
            .receptor_atoms
            .iter()
            .map(|atom| bounding_overlap(center, ligand_extent, atom))
            .fold(0.0, f64::max);
        candidate.coarse_score = score_from_overlap(candidate, config, maximum_overlap);
    }
    let mut selected: Vec<_> = (0..candidates.len()).collect();
    selected.sort_by(|left, right| {
        candidates[*left]
            .coarse_score
            .total_cmp(&candidates[*right].coarse_score)
            .then_with(|| candidates[*left].key.cmp(&candidates[*right].key))
    });
    selected.truncate(config.coarse_keep.min(selected.len()));
    Ok(selected)
}

/// Research-only coarse pass that fills [`SelectionCounters`] from the loops
/// themselves. Scoring, ordering, and truncation are identical to the product
/// pass; only observation and the pre-work cap reservation are added.
#[cfg(feature = "research-instrumentation")]
pub(crate) fn coarse_select_instrumented(
    candidates: &mut [Candidate],
    input: &SearchInput,
    config: &SearchConfig,
    counters: &mut SelectionCounters,
    cap: &mut SelectionCap,
) -> Result<Vec<usize>, SearchError> {
    for candidate in &mut *candidates {
        cap.reserve(input.receptor_atoms.len() as u64)?;
        counters.coarse_candidates_scored += 1;
        let mut center = crate::Vec3::default();
        for position in &candidate.coordinates_angstrom {
            center = center.plus(*position);
            counters.coarse_ligand_atom_ops += 1;
        }
        center = center.scale(1.0 / candidate.coordinates_angstrom.len() as f64);
        let mut ligand_extent: f64 = 0.0;
        for (position, atom) in candidate.coordinates_angstrom.iter().zip(&input.ligand_atoms) {
            ligand_extent = ligand_extent.max(position.minus(center).norm() + atom.vdw_radius_angstrom);
            counters.coarse_ligand_atom_ops += 1;
        }
        let mut maximum_overlap: f64 = 0.0;
        for atom in &input.receptor_atoms {
            maximum_overlap = maximum_overlap.max(bounding_overlap(center, ligand_extent, atom));
            counters.coarse_receptor_overlap_checks += 1;
        }
        candidate.coarse_score = score_from_overlap(candidate, config, maximum_overlap);
    }
    let mut selected: Vec<_> = (0..candidates.len()).collect();
    selected.sort_by(|left, right| {
        candidates[*left]
            .coarse_score
            .total_cmp(&candidates[*right].coarse_score)
            .then_with(|| candidates[*left].key.cmp(&candidates[*right].key))
    });
    selected.truncate(config.coarse_keep.min(selected.len()));
    Ok(selected)
}

pub(crate) fn detailed_select(
    candidates: &mut [Candidate],
    coarse_indices: &[usize],
    input: &SearchInput,
    config: &SearchConfig,
) -> Result<Vec<usize>, SearchError> {
    for &candidate_index in coarse_indices {
        let candidate = &mut candidates[candidate_index];
        let mut maximum_overlap: f64 = 0.0;
        let mut minimum_gap = f64::INFINITY;
        for (position, ligand_atom) in candidate
            .coordinates_angstrom
            .iter()
            .zip(&input.ligand_atoms)
        {
            for receptor_atom in &input.receptor_atoms {
                let distance = position.minus(receptor_atom.position_angstrom).norm();
                let gap =
                    distance - ligand_atom.vdw_radius_angstrom - receptor_atom.vdw_radius_angstrom;
                minimum_gap = minimum_gap.min(gap);
                maximum_overlap = maximum_overlap.max((-gap).max(0.0));
            }
        }
        candidate.minimum_receptor_gap_angstrom = if minimum_gap.is_finite() {
            Some(minimum_gap)
        } else {
            None
        };
        candidate.detailed_score = score_from_overlap(candidate, config, maximum_overlap);
    }
    let mut selected = coarse_indices.to_vec();
    selected.sort_by(|left, right| {
        candidates[*left]
            .detailed_score
            .total_cmp(&candidates[*right].detailed_score)
            .then_with(|| {
                candidates[*left]
                    .coarse_score
                    .total_cmp(&candidates[*right].coarse_score)
            })
            .then_with(|| candidates[*left].key.cmp(&candidates[*right].key))
    });
    selected.truncate(config.refinement_keep.min(selected.len()));
    Ok(selected)
}

/// Research-only detailed pass that fills [`SelectionCounters`] from the nested
/// ligand/receptor loops. Scoring, ordering, and truncation are identical to the
/// product pass.
#[cfg(feature = "research-instrumentation")]
pub(crate) fn detailed_select_instrumented(
    candidates: &mut [Candidate],
    coarse_indices: &[usize],
    input: &SearchInput,
    config: &SearchConfig,
    counters: &mut SelectionCounters,
    cap: &mut SelectionCap,
) -> Result<Vec<usize>, SearchError> {
    for &candidate_index in coarse_indices {
        cap.reserve(
            (input.ligand_atoms.len() as u64)
                .checked_mul(input.receptor_atoms.len() as u64)
                .ok_or_else(|| {
                    SearchError::new(
                        SearchErrorCode::AllocationOverflow,
                        "selection detailed pair count overflowed",
                    )
                })?,
        )?;
        let candidate = &mut candidates[candidate_index];
        counters.detailed_candidates_scored += 1;
        let mut maximum_overlap: f64 = 0.0;
        let mut minimum_gap = f64::INFINITY;
        for (position, ligand_atom) in candidate
            .coordinates_angstrom
            .iter()
            .zip(&input.ligand_atoms)
        {
            for receptor_atom in &input.receptor_atoms {
                let distance = position.minus(receptor_atom.position_angstrom).norm();
                let gap =
                    distance - ligand_atom.vdw_radius_angstrom - receptor_atom.vdw_radius_angstrom;
                minimum_gap = minimum_gap.min(gap);
                maximum_overlap = maximum_overlap.max((-gap).max(0.0));
                counters.detailed_atom_pair_checks += 1;
            }
        }
        candidate.minimum_receptor_gap_angstrom = if minimum_gap.is_finite() {
            Some(minimum_gap)
        } else {
            None
        };
        candidate.detailed_score = score_from_overlap(candidate, config, maximum_overlap);
    }
    let mut selected = coarse_indices.to_vec();
    selected.sort_by(|left, right| {
        candidates[*left]
            .detailed_score
            .total_cmp(&candidates[*right].detailed_score)
            .then_with(|| {
                candidates[*left]
                    .coarse_score
                    .total_cmp(&candidates[*right].coarse_score)
            })
            .then_with(|| candidates[*left].key.cmp(&candidates[*right].key))
    });
    selected.truncate(config.refinement_keep.min(selected.len()));
    Ok(selected)
}

fn bounding_overlap(center: crate::Vec3, ligand_extent: f64, atom: &ReceptorAtom) -> f64 {
    let gap =
        center.minus(atom.position_angstrom).norm() - ligand_extent - atom.vdw_radius_angstrom;
    (-gap).max(0.0)
}
