//! Semantic correspondence between selection slots and candidate origins.
//!
//! The 64-slot selection table and the fixed64 allocation share a slot space,
//! but a slot is not a candidate ordinal. This module records, for every slot,
//! which candidate family produced it and how it relates to its siblings:
//!
//! * `Control` — a V7 control pose (pocket-centred slots 0..7, uniform-source
//!   slots 8..23).
//! * `DeterministicSo3` — an independent so3 rotation sequence per slot.
//! * `TrueConformer` — a conformer-bound rotation; two slots can bind the same
//!   conformer rank, so the relation is one conformer to many slots.
//! * `FeaturePair` — a ligand-feature / receptor-feature pair selected by the
//!   slot's lane offset.
//! * `Retained` — an exact passthrough of a previously allocated source
//!   ordinal; the candidate is a *declared* duplicate, not a new identity.
//!
//! The module is pure: it reads the table, never re-orders candidates, and
//! never touches the evaluator or the slot receipts.

use std::collections::BTreeMap;

use crate::fixed64::{
    Fixed64Lane, FIXED64_CANDIDATE_COUNT, FIXED64_LANE_RANGES, RETAINED_SOURCE_INDICES,
    TRUE_CONFORMER_SLOT_RANKS,
};
use crate::selection_slots::{SelectionSlotSource, SelectionSlotTable};
use crate::{SearchError, SearchErrorCode};

/// Version of the correspondence contract recorded with every report.
pub const CANDIDATE_CORRESPONDENCE_CONTRACT_ID: &str = "o24.engine_v2_64slot.correspondence/1.0.0";

/// Which candidate family produced a slot.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum CandidateOrigin {
    /// A V7 control source (`0..=23`).
    Control { control_index: u32 },
    /// A deterministic so3 rotation (`0..=11` within the lane).
    DeterministicSo3 { sequence_index: u8 },
    /// A conformer-bound rotation (`sequence_index`, `conformer_rank`).
    TrueConformer {
        sequence_index: u8,
        conformer_rank: u8,
    },
    /// A feature-pair slot; `pair_ordinal` is the lane offset that selects the
    /// pair (and therefore the pair receipt).
    FeaturePair {
        lane: Fixed64Lane,
        pair_ordinal: u32,
    },
    /// An exact passthrough of a retained source ordinal.
    Retained { source_ordinal: u32 },
}

/// How a slot relates to the other slots that may carry the same candidate.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SlotRelation {
    /// The slot is the only slot bound to its candidate source.
    Independent,
    /// The slot shares a conformer rank with the listed slots; placements still
    /// differ, so the candidates are not proven equal.
    ConformerShared { conformer_rank: u8 },
    /// The slot is a declared duplicate: it passes through the listed source
    /// ordinal exactly.
    RetainedFrom { source_ordinal: u32 },
}

/// One slot's origin and relation.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SlotCorrespondence {
    pub slot_index: usize,
    pub origin: CandidateOrigin,
    pub relation: SlotRelation,
}

/// The full 64-slot correspondence report.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SelectionSlotCorrespondence {
    entries: [SlotCorrespondence; FIXED64_CANDIDATE_COUNT],
    conformer_groups: BTreeMap<u8, Vec<usize>>,
    retained_duplicates: BTreeMap<usize, u32>,
}

impl SelectionSlotCorrespondence {
    #[must_use]
    pub fn entries(&self) -> &[SlotCorrespondence; FIXED64_CANDIDATE_COUNT] {
        &self.entries
    }

    #[must_use]
    pub fn entry(&self, slot_index: usize) -> Option<&SlotCorrespondence> {
        self.entries.get(slot_index)
    }

    /// Conformer rank to the slots that bind it.
    #[must_use]
    pub fn conformer_groups(&self) -> &BTreeMap<u8, Vec<usize>> {
        &self.conformer_groups
    }

    /// Retained slot index to the source ordinal it passes through.
    #[must_use]
    pub fn retained_duplicates(&self) -> &BTreeMap<usize, u32> {
        &self.retained_duplicates
    }

    /// Declared duplicates inside the slot space (retained passthroughs).
    #[must_use]
    pub fn declared_duplicate_count(&self) -> usize {
        self.retained_duplicates.len()
    }
}

/// Derive the correspondence report from a selection-slot table.
///
/// Fails closed with `InternalInvariant` if a slot's lane and source fields
/// disagree, because that state would invalidate the correspondence report
/// rather than the search itself.
pub fn selection_slot_correspondence(
    table: &SelectionSlotTable,
) -> Result<SelectionSlotCorrespondence, SearchError> {
    let mut entries: Vec<SlotCorrespondence> = Vec::with_capacity(FIXED64_CANDIDATE_COUNT);
    let mut conformer_groups: BTreeMap<u8, Vec<usize>> = BTreeMap::new();
    let mut retained_duplicates: BTreeMap<usize, u32> = BTreeMap::new();
    for slot in table.slots() {
        let lane = slot.lane();
        let (lane_start, _) = FIXED64_LANE_RANGES
            .iter()
            .find_map(|(candidate_lane, start, end)| {
                (*candidate_lane == lane).then_some((*start, *end))
            })
            .ok_or_else(|| correspondence_error("slot lane is not in the frozen ranges"))?;
        let lane_offset = u32::try_from(slot.slot_index() - lane_start)
            .map_err(|_| correspondence_error("lane offset does not fit u32"))?;
        let origin = match slot.source() {
            SelectionSlotSource::V7Control(index) => CandidateOrigin::Control {
                control_index: index,
            },
            SelectionSlotSource::So3 {
                sequence_index,
                true_conformer_rank,
            } => match true_conformer_rank {
                Some(conformer_rank) => CandidateOrigin::TrueConformer {
                    sequence_index,
                    conformer_rank,
                },
                None => CandidateOrigin::DeterministicSo3 { sequence_index },
            },
            SelectionSlotSource::FeaturePair => CandidateOrigin::FeaturePair {
                lane,
                pair_ordinal: lane_offset,
            },
            SelectionSlotSource::Retained(source_ordinal) => {
                let expected = RETAINED_SOURCE_INDICES
                    .get(usize::try_from(lane_offset).unwrap_or(usize::MAX))
                    .copied();
                if expected != Some(source_ordinal) {
                    return Err(correspondence_error(
                        "retained slot does not bind the frozen source ordinal",
                    ));
                }
                CandidateOrigin::Retained { source_ordinal }
            }
        };
        let mut relation = SlotRelation::Independent;
        if let CandidateOrigin::TrueConformer { conformer_rank, .. } = origin {
            conformer_groups
                .entry(conformer_rank)
                .or_default()
                .push(slot.slot_index());
        }
        if let CandidateOrigin::Retained { source_ordinal } = origin {
            retained_duplicates.insert(slot.slot_index(), source_ordinal);
            relation = SlotRelation::RetainedFrom { source_ordinal };
        }
        entries.push(SlotCorrespondence {
            slot_index: slot.slot_index(),
            origin,
            relation,
        });
    }
    // A conformer rank is shared only when more than one slot binds it; the
    // relation is finalised after the whole table is walked so order does not
    // affect the verdict.
    for entry in &mut entries {
        if let CandidateOrigin::TrueConformer { conformer_rank, .. } = entry.origin {
            if conformer_groups
                .get(&conformer_rank)
                .is_some_and(|slots| slots.len() > 1)
            {
                entry.relation = SlotRelation::ConformerShared { conformer_rank };
            }
        }
    }
    let entries: [SlotCorrespondence; FIXED64_CANDIDATE_COUNT] = entries
        .try_into()
        .map_err(|_| correspondence_error("correspondence is not exactly 64 entries"))?;
    Ok(SelectionSlotCorrespondence {
        entries,
        conformer_groups,
        retained_duplicates,
    })
}

/// Build a placeholder entry list for a lane/offset pair; used by the negative
/// unit test and by future callers that need the origin without a table.
pub fn origin_for_lane(
    lane: Fixed64Lane,
    lane_offset: u32,
) -> Result<CandidateOrigin, SearchError> {
    let (_, start, end) = FIXED64_LANE_RANGES
        .iter()
        .find(|(candidate_lane, _, _)| *candidate_lane == lane)
        .ok_or_else(|| correspondence_error("lane is not in the frozen ranges"))?;
    let width = u32::try_from(end - start + 1).unwrap_or(0);
    if lane_offset >= width {
        return Err(correspondence_error("lane offset is outside the lane"));
    }
    Ok(match lane {
        Fixed64Lane::PocketCenteredControls => CandidateOrigin::Control {
            control_index: lane_offset,
        },
        Fixed64Lane::UniformSourceControls => CandidateOrigin::Control {
            control_index: lane_offset + 8,
        },
        Fixed64Lane::DeterministicIndependentSo3 => CandidateOrigin::DeterministicSo3 {
            sequence_index: u8::try_from(lane_offset).unwrap_or(u8::MAX),
        },
        Fixed64Lane::TrueConformerIndependentSo3 => CandidateOrigin::TrueConformer {
            sequence_index: u8::try_from(lane_offset).unwrap_or(u8::MAX),
            conformer_rank: TRUE_CONFORMER_SLOT_RANKS
                .get(usize::try_from(lane_offset).unwrap_or(usize::MAX))
                .copied()
                .ok_or_else(|| correspondence_error("true conformer rank is missing"))?,
        },
        Fixed64Lane::PairedRetainedControls => CandidateOrigin::Retained {
            source_ordinal: RETAINED_SOURCE_INDICES
                .get(usize::try_from(lane_offset).unwrap_or(usize::MAX))
                .copied()
                .ok_or_else(|| correspondence_error("retained source ordinal is missing"))?,
        },
        _ => CandidateOrigin::FeaturePair {
            lane,
            pair_ordinal: lane_offset,
        },
    })
}

fn correspondence_error(message: &'static str) -> SearchError {
    SearchError::new(SearchErrorCode::InternalInvariant, message)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn origin_for_every_frozen_slot_is_total_and_classified() {
        for (lane, start, end) in FIXED64_LANE_RANGES {
            for slot_index in start..=end {
                let lane_offset = u32::try_from(slot_index - start).expect("offset fits u32");
                let origin = origin_for_lane(lane, lane_offset).expect("every frozen slot maps");
                match origin {
                    CandidateOrigin::Control { .. } => assert!(matches!(
                        lane,
                        Fixed64Lane::PocketCenteredControls | Fixed64Lane::UniformSourceControls
                    )),
                    CandidateOrigin::DeterministicSo3 { .. } => {
                        assert_eq!(lane, Fixed64Lane::DeterministicIndependentSo3);
                    }
                    CandidateOrigin::TrueConformer { conformer_rank, .. } => {
                        assert_eq!(lane, Fixed64Lane::TrueConformerIndependentSo3);
                        assert!((2..=8).contains(&conformer_rank));
                    }
                    CandidateOrigin::FeaturePair { .. } => {
                        assert!((44..=59).contains(&slot_index));
                    }
                    CandidateOrigin::Retained { source_ordinal } => {
                        assert_eq!(lane, Fixed64Lane::PairedRetainedControls);
                        assert!(RETAINED_SOURCE_INDICES.contains(&source_ordinal));
                    }
                }
            }
        }
    }

    #[test]
    fn conformer_ranks_repeat_exactly_for_the_frozen_table() {
        let mut groups: BTreeMap<u8, Vec<usize>> = BTreeMap::new();
        for (offset, rank) in TRUE_CONFORMER_SLOT_RANKS.iter().enumerate() {
            let slot_index = 36 + offset;
            let lane_offset = u32::try_from(offset).expect("offset fits u32");
            let origin = origin_for_lane(Fixed64Lane::TrueConformerIndependentSo3, lane_offset)
                .expect("true conformer slot maps");
            assert_eq!(
                origin,
                CandidateOrigin::TrueConformer {
                    sequence_index: lane_offset as u8,
                    conformer_rank: *rank,
                }
            );
            groups.entry(*rank).or_default().push(slot_index);
        }
        assert_eq!(groups.get(&2), Some(&vec![36, 43]));
        for rank in 3..=8 {
            assert_eq!(groups.get(&rank).map(Vec::len), Some(1));
        }
    }

    #[test]
    fn retained_slots_pass_through_the_frozen_source_ordinals() {
        for (offset, ordinal) in RETAINED_SOURCE_INDICES.iter().enumerate() {
            let lane_offset = u32::try_from(offset).expect("offset fits u32");
            assert_eq!(
                origin_for_lane(Fixed64Lane::PairedRetainedControls, lane_offset),
                Ok(CandidateOrigin::Retained {
                    source_ordinal: *ordinal
                })
            );
        }
    }

    #[test]
    fn lane_offsets_outside_the_lane_are_rejected() {
        assert!(origin_for_lane(Fixed64Lane::PocketCenteredControls, 8).is_err());
        assert!(origin_for_lane(Fixed64Lane::PairedRetainedControls, 4).is_err());
    }
}
